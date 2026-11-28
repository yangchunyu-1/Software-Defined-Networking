#!/usr/bin/env bash
# 02 部署：把 .oar 推给 ONOS 并激活（全程 REST，不依赖 onos-app CLI）
# 关键点：激活路径是 /applications/{name}/active，不是 /activate（后者 404）
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
source "$HERE/env.sh"

OAR=$(ls -1 "$WORK"/gwarp/target/*.oar 2>/dev/null | head -1 || true)
[ -n "$OAR" ] || { echo "找不到 .oar，先跑 bash scripts/01_build.sh"; exit 1; }

echo "== 目标 ONOS: $REST"
code=$(curl -s --noproxy "*" -m 5 "${AUTH[@]}" "$REST/applications" -o /dev/null -w '%{http_code}' || true)
[ "$code" = "200" ] || { echo "REST 不可达（$code）。先确认 ONOS 起来了，或 export ONOS_HOST=<IP>"; exit 1; }

echo "== 若已安装旧版本，先卸掉（保证处理器不重复注册）"
curl -s --noproxy "*" -m 30 "${AUTH[@]}" -X DELETE "$REST/applications/$APP_NAME" -o /dev/null -w '   DELETE -> %{http_code}\n' || true
sleep 2

echo "== 上传并激活：$OAR"
curl -s --noproxy "*" -m 120 "${AUTH[@]}" -X POST \
  -H 'Content-Type: application/octet-stream' \
  --data-binary "@$OAR" \
  "$REST/applications?activate=true" \
  -o /dev/null -w '   POST   -> %{http_code}\n'

echo "== 等待 ACTIVE"
state=""
for i in $(seq 1 20); do
  state=$(curl -s --noproxy "*" -m 5 "${AUTH[@]}" "$REST/applications/$APP_NAME" \
          | tr ',' '\n' | grep -o '"state":"[A-Z]*"' | head -1 | cut -d'"' -f4)
  printf '   %2ds state=%s\n' $((i*2)) "${state:-?}"
  [ "$state" = "ACTIVE" ] && break
  sleep 2
done
[ "$state" = "ACTIVE" ] || { echo "没有进入 ACTIVE，看 ONOS 日志：docker logs --tail 80 <onos容器> | grep -i gwarp"; exit 1; }

echo
echo "== 校验三件事"
echo "-- (a) 应用状态"
curl -s --noproxy "*" -m 5 "${AUTH[@]}" "$REST/applications/$APP_NAME" \
  | python3 -c 'import sys,json; d=json.load(sys.stdin); a=d.get("applications",[d])[0]; print("   name=%s state=%s version=%s" % (a.get("name"),a.get("state"),a.get("version")))'

echo "-- (b) 交换机上的 ARP 上送规则（应看到 priority=60000 的一条，动作 CONTROLLER）"
DEV=$(curl -s --noproxy "*" -m 5 "${AUTH[@]}" "$REST/devices" | python3 -c 'import sys,json; d=json.load(sys.stdin); ds=d.get("devices",[]); print(ds[0]["id"] if ds else "")')
if [ -n "$DEV" ]; then
  curl -s --noproxy "*" -m 10 "${AUTH[@]}" "$REST/flows/$DEV" \
    | python3 -c '
import sys, json
d = json.load(sys.stdin)
rows = [f for f in d.get("flows", [])
        if "0x0806" in json.dumps(f).lower() or "arp" in json.dumps(f).lower()]
rows.sort(key=lambda f: -f.get("priority", 0))
for f in rows[:6]:
    print("   priority=%-6s appId=%-28s treat=%s" % (
        f.get("priority"), f.get("appId"),
        ";".join(t.get("type") for t in f.get("treatment", {}).get("instructions", []))))
print("   ARP 相关规则共 %d 条" % len(rows))
'
else
  echo "   没有交换机上线，确认 Mininet 已连到 $ONOS_HOST:$ONOS_OF_PORT"
fi

echo "-- (c) 组件配置（processorTier=0 表示抢在 proxyarp(1)/fwd(2) 之前）"
curl -s --noproxy "*" -m 5 "${AUTH[@]}" "$REST/configuration/$APP_COMPONENT" \
  | head -c 400 || true
echo
echo
echo "下一步：bash scripts/10_e41.sh"
