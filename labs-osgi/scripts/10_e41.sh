#!/usr/bin/env bash
# E4-1 优先级验证：同一套拓扑跑两轮，唯一变量是处理器优先级
#   tier=0 → 抢在 proxyarp(1)/fwd(2) 之前：h2 收不到这条 ARP 请求
#   tier=3 → 排在 fwd(2) 之后：fwd 先泛洪，h2 一定收到请求
# 两轮对比就是"优先级决定谁先看到包"的硬证据。
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
source "$HERE/env.sh"
source "$HERE/lib_logs.sh"

PASS=0; FAIL=0
ok()  { printf '  [PASS] %s\n' "$*"; PASS=$((PASS+1)); }
ng()  { printf '  [FAIL] %s\n' "$*"; FAIL=$((FAIL+1)); }

JF="$WORK/gwarp/src/main/java/com/synx/gwarp/GwArpComponent.java"
[ -f "$JF" ] || { echo "找不到工程，先跑 bash scripts/01_build.sh"; exit 1; }

set_tier() {
  sed -i -E 's/("processorTier=)[0-9]+"/\1'"$1"'"/' "$JF"
  printf '  源码默认值：%s\n' "$(grep -o '"processorTier=[0-9]*"' "$JF" | head -1)"
}

rebuild_deploy() {
  echo "  重编译（约 30s~2min）..."
  ( cd "$WORK/gwarp" && mvn -q -B clean install -DskipTests ) || { echo "  编译失败"; exit 1; }
  bash "$HERE/02_deploy.sh" >/dev/null 2>&1 || { echo "  部署失败，手工跑 02_deploy.sh 看原因"; exit 1; }
}

run_round() {  # $1=tier  $2=tag
  set_tier "$1"
  rebuild_deploy
  sleep 3
  echo "  采集（tier=$1, tag=$2）..."
  sudo python3 "$HERE/topo_e4.py" --tag "$2" --target "$GW_IP" \
      --ctrl "$ONOS_HOST" --ofport "$ONOS_OF_PORT" --restport "$ONOS_REST_PORT" \
      --user "$ONOS_USER" --pwd "$ONOS_PASS" --evid "$EVID" | tail -12
  grab_gwarp_logs "$EVID/${2}_logs.txt"
}

echo "=============================================="
echo " E4-1 优先级抢占 + block 生效"
echo "=============================================="

echo "== 预检"
st=$(curl -s --noproxy "*" -m 5 "${AUTH[@]}" "$REST/applications/$APP_NAME" | tr ',' '\n' | grep -o '"state":"[A-Z]*"' | head -1 | cut -d'"' -f4)
[ "$st" = "ACTIVE" ] || { echo "App 未激活（state=${st:-未安装}），先跑 02_deploy.sh"; exit 1; }
echo "  App=$APP_NAME state=$st"

echo
echo "== 第 1 轮：tier=0（我们第一个看到包）"
run_round 0 tier0

echo
echo "== 第 2 轮：tier=3（排在 fwd 之后）"
run_round 3 tier3

echo
echo "== 恢复默认 tier=0 并重新部署（别把 tier=3 留给答辩）"
set_tier 0
rebuild_deploy

echo
echo "== 判定"
r0=$(grep -c "Unicast reply" "$EVID/tier0_h1_arping.txt" 2>/dev/null || echo 0)
m0=$(grep -o '\[[0-9a-f:]\{17\}\]' "$EVID/tier0_h1_arping.txt" 2>/dev/null | head -1 | tr -d '[]')
q0=$(tcpdump -r "$EVID/tier0_h2.pcap" -nn -e arp 2>/dev/null | grep -c "who-has ${GW_IP}" || true)
r3=$(grep -c "Unicast reply" "$EVID/tier3_h1_arping.txt" 2>/dev/null || echo 0)
q3=$(tcpdump -r "$EVID/tier3_h2.pcap" -nn -e arp 2>/dev/null | grep -c "who-has ${GW_IP}" || true)

echo "  tier0: h1 收到 reply=$r0 条, sender=${m0:-无}, h2 侧看到 ARP 请求=$q0 条"
echo "  tier3: h1 收到 reply=$r3 条,                h2 侧看到 ARP 请求=$q3 条"
echo
[ "$r0" -ge 1 ] && ok "tier0 时代答成功（h1 拿到了 ${GW_IP} 的 MAC）" \
                || ng "tier0 没有代答，先看 $EVID/tier0_logs.txt 有没有 HIT 行"
[ "${m0:-}" = "$GW_MAC" ] && ok "reply 的 sender MAC = $GW_MAC，确认是本插件答的，不是 proxyarp" \
                          || ng "sender MAC 是 ${m0:-空}，不是固定网关 MAC $GW_MAC"
[ "$q0" -eq 0 ] && ok "tier0：h2 完全没看到这条请求 → block 生效，fwd 没能泛洪" \
                || ng "tier0：h2 仍收到 $q0 条请求 → block 没生效或 fwd 排在前面"
[ "$q3" -ge 1 ] && ok "tier3：h2 收到 $q3 条请求 → 排在 fwd 之后就一定先被泛洪，优先级的作用被反证" \
                || ng "tier3：h2 没收到请求，说明对照没成立（fwd 可能没开）"

if [ -s "$EVID/tier0_logs.txt" ]; then
  ok "日志已落盘：$EVID/tier0_logs.txt（把 HIT 行的 blocked=true / isHandled=true 截给答辩）"
else
  ng "没抓到 GwArp 日志：export ONOS_LOG_FILE=<karaf.log 路径> 或确认 docker 容器名含 onos"
fi

echo
echo "----------------------------------------------"
printf "E4-1：PASS %d / FAIL %d\n" "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ] && echo "证据齐了。截图对应 S4-a(应用状态) / S4-b(karaf apps) / S4-c(日志)" || echo "按上面 FAIL 行的提示逐条修"
exit $([ "$FAIL" -eq 0 ] && echo 0 || echo 1)
