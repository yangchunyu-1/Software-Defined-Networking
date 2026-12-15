#!/usr/bin/env bash
# 14 真机端到端闭环验收：启动 15 台 Mininet OVS + TCLink 真实拓扑，
#    通过应用平面独立 CLI `project/application_plane/delay_cli.py` 触发 ONOS 插件主动发包测时延、
#    核对物理基线误差，并联动 path.dijkstra() 展示跳数 vs 实测时延选路对比。
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
APP_PLANE_DIR=$(cd "$HERE/../../../application_plane" && pwd)
source "$HERE/env.sh"

SWITCHES=${SWITCHES:-15}
SEED=${SEED:-2026}
ROUNDS=${ROUNDS:-5}
TRUTH_JSON="/tmp/mininet_baseline_${SWITCHES}sw.json"

rm -f "$TRUTH_JSON"
service openvswitch-switch start >/dev/null 2>&1 || true

echo "== [1/3] 启动 ${SWITCHES} 台 Mininet OVS 真机拓扑（TCLink 注入真实物理时延）..."
sudo python3 "$HERE/topo_probe.py" \
    --ctrl "$ONOS_HOST" \
    --ofport "$ONOS_OF_PORT" \
    --restport "$ONOS_REST_PORT" \
    --user "$ONOS_USER" \
    --pwd "$ONOS_PASS" \
    --switches "$SWITCHES" \
    --seed "$SEED" \
    --truth-out "$TRUTH_JSON" \
    --skip-probe \
    --hold 45 &
TOPO_PID=$!

cleanup() {
    kill "$TOPO_PID" >/dev/null 2>&1 || true
    wait "$TOPO_PID" 2>/dev/null || true
    mn -c >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "== [2/3] 等待 ONOS 完成 ${SWITCHES} 台交换机与全部 LLDP 链路收敛..."
for _ in $(seq 1 40); do
    [ -s "$TRUTH_JSON" ] && break
    sleep 1
done
[ -s "$TRUTH_JSON" ] || { echo "[FAIL] 拓扑未在预期时间内就绪"; exit 1; }

echo "== [3/3] 执行应用平面独立入口 python3 delay_cli.py --trigger --baseline --route-demo ..."
python3 "$APP_PLANE_DIR/delay_cli.py" \
    --onos-url "http://${ONOS_HOST}:${ONOS_REST_PORT}" \
    --user "$ONOS_USER" \
    --password "$ONOS_PASS" \
    --trigger \
    --rounds "$ROUNDS" \
    --baseline "$TRUTH_JSON" \
    --route-demo
