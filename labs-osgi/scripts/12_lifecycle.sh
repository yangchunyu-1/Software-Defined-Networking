#!/usr/bin/env bash
# S4-f 生命周期：连续重装两次，证明 @Deactivate 真的把处理器撤掉了
# 判据不是"看起来正常"，而是日志里的实例 id：
#   每次激活生成新 id；若最后一次发包时日志里出现两个 id，就是旧处理器没被 removeProcessor。
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
source "$HERE/env.sh"
source "$HERE/lib_logs.sh"

PASS=0; FAIL=0
ok() { printf '  [PASS] %s\n' "$*"; PASS=$((PASS+1)); }
ng() { printf '  [FAIL] %s\n' "$*"; FAIL=$((FAIL+1)); }

ids() { grep -o 'GwArp\]\[[0-9a-f]\{8\}\]' "$1" 2>/dev/null | sed 's/.*\[\([0-9a-f]*\)\]/\1/' | sort -u; }
shot() {  # $1=tag  → 起拓扑发包 + 抓增量日志
  grab_gwarp_logs "$EVID/raw_$1.txt"
  local n; n=$(wc -l < "$EVID/raw_$1.txt")
  echo "  发包（$1）..."
  sudo python3 "$HERE/topo_e4.py" --tag "$1" --target "$GW_IP" \
      --ctrl "$ONOS_HOST" --ofport "$ONOS_OF_PORT" --restport "$ONOS_REST_PORT" \
      --user "$ONOS_USER" --pwd "$ONOS_PASS" --evid "$EVID" >/dev/null 2>&1
  grab_gwarp_logs "$EVID/raw2_$1.txt"
  tail -n +$((n + 1)) "$EVID/raw2_$1.txt" > "$EVID/delta_$1.txt"
}

echo "=============================================="
echo " S4-f 生命周期：重装两次，检查处理器是否残留"
echo "=============================================="

echo "== 第 0 轮：基线"
shot life_a
a_ids=$(ids "$EVID/delta_life_a.txt")
echo "  本轮日志出现的实例 id: ${a_ids:-无}"
[ -n "$a_ids" ] || { echo "抓不到 GwArp 日志，先 export ONOS_LOG_FILE=<karaf.log 全路径>"; exit 1; }
[ "$(echo "$a_ids" | wc -l)" -eq 1 ] && ok "基线：只有 1 个实例在干活（${a_ids}）" \
                                    || ng "基线就有 $(echo "$a_ids" | wc -l) 个实例，检查是否装了两份"

echo
echo "== 第 1 次重装"
bash "$HERE/02_deploy.sh" >/dev/null 2>&1 || { echo "  重装失败"; exit 1; }
sleep 2
grab_gwarp_logs "$EVID/raw_re1.txt"
grep -q "DEACTIVATED" "$EVID/raw_re1.txt" && ok "第 1 次重装：日志里有 DEACTIVATED（旧处理器已撤）" \
                                          || ng "第 1 次重装：没有 DEACTIVATED，@Deactivate 没执行或没清理"

shot life_b
b_ids=$(ids "$EVID/delta_life_b.txt")
echo "  本轮实例 id: ${b_ids:-无}"
[ "$(echo "$b_ids" | wc -l)" -eq 1 ] && ok "第 1 次重装后仍只有 1 个实例（${b_ids}）" \
                                    || ng "第 1 次重装后出现 $(echo "$b_ids" | wc -l) 个实例：$(echo "$b_ids" | tr '\n' ' ')"
[ "${b_ids:-}" != "${a_ids:-}" ] && ok "实例 id 已更换（$a_ids → $b_ids），说明 bundle 真的重启了" \
                                || ng "实例 id 没变，可能根本没重新加载"

echo
echo "== 第 2 次重装"
bash "$HERE/02_deploy.sh" >/dev/null 2>&1 || { echo "  重装失败"; exit 1; }
sleep 2
shot life_c
c_ids=$(ids "$EVID/delta_life_c.txt")
echo "  本轮实例 id: ${c_ids:-无}"
[ "$(echo "$c_ids" | wc -l)" -eq 1 ] && ok "第 2 次重装后仍只有 1 个实例（${c_ids}）→ 无重复注册" \
                                    || ng "第 2 次重装后出现 $(echo "$c_ids" | wc -l) 个实例：$(echo "$c_ids" | tr '\n' ' ')（旧处理器泄漏）"

echo
echo "== 停用后 punt 规则是否撤销"
# 坑：punt 规则归属 org.onosproject.core（不是本应用的 appId），ONOS 只对**在线设备**
# 下发删除；拓扑一停，规则必然留在 flow store 里。所以先起一个保持 50 秒的拓扑。
count60000() {
  curl -s --noproxy "*" -m 10 "${AUTH[@]}" "$REST/flows" 2>/dev/null \
    | python3 -c 'import sys,json
try:
    d=json.load(sys.stdin)
except Exception:
    print(-1); raise SystemExit
print(sum(1 for f in d.get("flows",[]) if f.get("priority")==60000))'
}

sudo python3 "$HERE/topo_e4.py" --tag hold --target "$GW_IP" \
    --ctrl "$ONOS_HOST" --ofport "$ONOS_OF_PORT" --restport "$ONOS_REST_PORT" \
    --user "$ONOS_USER" --pwd "$ONOS_PASS" --evid "$EVID" --hold 50 >/dev/null 2>&1 &
TOPO_PID=$!

DEV=""
for _ in $(seq 1 25); do
  sleep 1
  DEV=$(curl -s --noproxy "*" -m 5 "${AUTH[@]}" "$REST/devices" 2>/dev/null \
        | python3 -c 'import sys,json
try:
    d=json.load(sys.stdin)
except Exception:
    raise SystemExit
for x in d.get("devices",[]):
    if x.get("available"):
        print(x["id"]); break' 2>/dev/null)
  [ -n "$DEV" ] && break
done

if [ -n "$DEV" ]; then
  echo "  设备在线: $DEV"
  echo "  停用前 priority=60000 规则数: $(count60000)"
  curl -s --noproxy "*" -m 30 "${AUTH[@]}" -X DELETE "$REST/applications/$APP_NAME" -o /dev/null -w '  DELETE -> %{http_code}\n'
  sleep 4
  left=$(count60000)
  echo "  停用后 priority=60000 规则数: $left"
  [ "$left" -eq 0 ] && ok "cancelPackets 生效：我们的 punt 规则已随应用停用撤掉" \
                    || ng "停用后仍有 $left 条 60000 规则残留（cancelPackets 没生效）"
else
  ng "等不到交换机在线，这条判据必须有设备在线才能验证"
fi

sudo pkill -f "topo_e4.py --tag hold" 2>/dev/null
wait $TOPO_PID 2>/dev/null

echo
echo "== 恢复：重新装回来"
bash "$HERE/02_deploy.sh" >/dev/null 2>&1 && ok "已重新部署并激活（当前实例见日志最新 ACTIVE 行）" || ng "恢复部署失败"

echo
echo "----------------------------------------------"
printf "S4-f：PASS %d / FAIL %d\n" "$PASS" "$FAIL"
exit $([ "$FAIL" -eq 0 ] && echo 0 || echo 1)
