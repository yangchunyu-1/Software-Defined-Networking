#!/usr/bin/env bash
# 13 真机主动发包链路时延测量验收（Mininet + OpenFlow 1.3 + TCLink + ONOS OSGi 插件）
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
source "$HERE/env.sh"

SWITCHES=${SWITCHES:-15}
SEED=${SEED:-2026}
ROUNDS=${ROUNDS:-5}
OUT_JSON="$EVID/probe_delay_${SWITCHES}sw.json"

echo "=============================================="
echo " 真机主动探测链路时延验收 (${SWITCHES} 台 OVS 交换机)"
echo "=============================================="

st=$(curl -s --noproxy "*" -m 5 "${AUTH[@]}" "$REST/applications/$APP_NAME" \
     | tr ',' '\n' | grep -o '"state":"[A-Z]*"' | head -1 | cut -d'"' -f4)
[ "$st" = "ACTIVE" ] || { echo "App 未激活（state=${st:-未安装}），先跑 01_build.sh + 02_deploy.sh"; exit 1; }

gwarp_st=$(curl -s --noproxy "*" -m 5 "${AUTH[@]}" "http://${ONOS_HOST}:${ONOS_REST_PORT}/onos/gwarp/status" || true)
echo "== 插件北向 REST /onos/gwarp/status: $gwarp_st"

sudo python3 "$HERE/topo_probe.py" \
    --ctrl "$ONOS_HOST" \
    --ofport "$ONOS_OF_PORT" \
    --restport "$ONOS_REST_PORT" \
    --user "$ONOS_USER" \
    --pwd "$ONOS_PASS" \
    --switches "$SWITCHES" \
    --seed "$SEED" \
    --rounds "$ROUNDS" \
    --out-json "$OUT_JSON"

echo
echo "== 验证 GET /onos/gwarp/probe/delays 缓存拉取接口"
code=$(curl -s --noproxy "*" -m 5 "${AUTH[@]}" \
       "http://${ONOS_HOST}:${ONOS_REST_PORT}/onos/gwarp/probe/delays" \
       -o /dev/null -w '%{http_code}')
echo "   GET /onos/gwarp/probe/delays -> HTTP $code"
[ "$code" = "200" ] || { echo "拉取缓存时延失败"; exit 1; }
echo "   真机证据已落盘: $OUT_JSON"
