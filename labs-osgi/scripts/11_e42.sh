#!/usr/bin/env bash
# E4-2 正交性：证明"网关 IP 归我答、同网段主机 IP 归 proxyarp 答"，两个包不会两边都答
# 判据不是"谁回了包"，而是"回包 sender MAC + 目标主机有没有收到请求"这两条合起来：
#   网关 IP → sender = 固定网关 MAC，且 h2 侧 0 条请求（我们拦下了，没泛洪）
#   主机 IP → sender = h2 真实 MAC，且 h2 侧 0 条请求（proxyarp 代答，h2 本人没参与）
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
source "$HERE/env.sh"
source "$HERE/lib_logs.sh"

H2_MAC=${H2_MAC:-00:00:00:00:00:02}
PASS=0; FAIL=0
ok() { printf '  [PASS] %s\n' "$*"; PASS=$((PASS+1)); }
ng() { printf '  [FAIL] %s\n' "$*"; FAIL=$((FAIL+1)); }

echo "=============================================="
echo " E4-2 正交性：网关 ARP vs 同网段主机 ARP"
echo "=============================================="

echo "== 预检"
app_st=$(curl -s --noproxy "*" -m 5 "${AUTH[@]}" "$REST/applications/$APP_NAME" | tr ',' '\n' | grep -o '"state":"[A-Z]*"' | head -1 | cut -d'"' -f4)
[ "$app_st" = "ACTIVE" ] || { echo "我们的 App 未激活（${app_st:-未安装}）"; exit 1; }
px_st=$(curl -s --noproxy "*" -m 5 "${AUTH[@]}" "$REST/applications/org.onosproject.proxyarp" | tr ',' '\n' | grep -o '"state":"[A-Z]*"' | head -1 | cut -d'"' -f4)
echo "  $APP_NAME = $app_st"
echo "  proxyarp   = ${px_st:-未安装}"
[ "$px_st" = "ACTIVE" ] || { echo "  !! proxyarp 不是 ACTIVE，组 B 没有对照组。先激活："; \
  echo "     curl -u \$ONOS_USER:\$ONOS_PASS -X POST \\"; \
  echo "       $REST/applications/org.onosproject.proxyarp/active"; exit 1; }

echo
echo "== 组 A：h1 去 ARP 网关 $GW_IP（应当只有我们答）"
sudo python3 "$HERE/topo_e4.py" --tag orth_gw --target "$GW_IP" \
    --ctrl "$ONOS_HOST" --ofport "$ONOS_OF_PORT" --restport "$ONOS_REST_PORT" \
    --user "$ONOS_USER" --pwd "$ONOS_PASS" --evid "$EVID" | tail -8
grab_gwarp_logs "$EVID/orth_gw_logs.txt"

echo
echo "== 组 B：h1 去 ARP 同网段主机 $HOST_IP（应当只有 proxyarp 答）"
sudo python3 "$HERE/topo_e4.py" --tag orth_host --target "$HOST_IP" \
    --ctrl "$ONOS_HOST" --ofport "$ONOS_OF_PORT" --restport "$ONOS_REST_PORT" \
    --user "$ONOS_USER" --pwd "$ONOS_PASS" --evid "$EVID" | tail -8
grab_gwarp_logs "$EVID/orth_host_logs.txt"

echo
echo "== 判定"
a_r=$(grep -c "Unicast reply" "$EVID/orth_gw_h1_arping.txt" 2>/dev/null || echo 0)
a_m=$(grep -o '\[[0-9a-f:]\{17\}\]' "$EVID/orth_gw_h1_arping.txt" 2>/dev/null | head -1 | tr -d '[]')
a_q=$(tcpdump -r "$EVID/orth_gw_h2.pcap" -nn -e arp 2>/dev/null | grep -c "who-has ${GW_IP}" || true)

b_r=$(grep -c "Unicast reply" "$EVID/orth_host_h1_arping.txt" 2>/dev/null || echo 0)
b_m=$(grep -o '\[[0-9a-f:]\{17\}\]' "$EVID/orth_host_h1_arping.txt" 2>/dev/null | head -1 | tr -d '[]')
b_q=$(tcpdump -r "$EVID/orth_host_h2.pcap" -nn -e arp 2>/dev/null | grep -c "who-has ${HOST_IP}" || true)

printf '  组A 网关%s : reply=%s sender=%s  h2看到请求=%s\n' "$GW_IP" "$a_r" "${a_m:-无}" "$a_q"
printf '  组B 主机%s : reply=%s sender=%s  h2看到请求=%s\n' "$HOST_IP" "$b_r" "${b_m:-无}" "$b_q"
echo
[ "$a_r" -ge 1 ] && [ "${a_m:-}" = "$GW_MAC" ] \
  && ok "组A：网关 IP 由本插件代答，sender=$GW_MAC" \
  || ng "组A：期望 sender=$GW_MAC，实际 ${a_m:-无}（reply=$a_r）"
[ "$a_q" -eq 0 ] && ok "组A：h2 没收到这条请求，说明我们 block 住了，没有旁路泛洪" \
  || ng "组A：h2 收到了 $a_q 条请求，说明还有别的处理器在泛洪"

[ "$b_r" -ge 1 ] && [ "${b_m:-}" = "$H2_MAC" ] \
  && ok "组B：主机 IP 的 reply sender=$H2_MAC（真机 MAC），不是我们代答" \
  || ng "组B：期望 sender=$H2_MAC，实际 ${b_m:-无}（reply=$b_r）"
[ "$b_q" -eq 0 ] && ok "组B：h2 没收到请求 → reply 由 proxyarp 代答，符合正交性预期" \
  || ng "组B：h2 收到 $b_q 条请求，说明 proxyarp 没代答（可能 h2 还没进 host store，多跑一次预热）"

[ "${a_m:-x}" != "${b_m:-y}" ] && ok "两组 sender MAC 不同：网关与主机各有归属，互不覆盖" \
  || ng "两组 sender MAC 相同，正交性不成立"

if grep -q "MISS tpa=${HOST_IP}" "$EVID/orth_host_logs.txt" 2>/dev/null; then
  ok "日志里组B 是 MISS 放行（$(grep -c "MISS tpa=${HOST_IP}" "$EVID/orth_host_logs.txt") 次），可当答辩证据"
else
  ng "日志里没找到 MISS tpa=${HOST_IP}：export ONOS_LOG_FILE=<karaf.log> 后再跑一次"
fi

echo
echo "----------------------------------------------"
printf "E4-2：PASS %d / FAIL %d\n" "$PASS" "$FAIL"
exit $([ "$FAIL" -eq 0 ] && echo 0 || echo 1)
