#!/usr/bin/env bash
# 丙的实验公共配置。其它脚本都 source 这个文件，改这里就够了。
# 用法：source scripts/env.sh    （不要直接执行）

# ---- ONOS 连接 ----
# ONOS 若跑在本机（WSL 内直接跑 java 或 docker --network host），保持 127.0.0.1；
# 若 ONOS 跑在 Windows 的 Docker Desktop，Mininet 在 WSL 里，这里必须填 Windows 主机 IP，
# 否则 6653 端口连不上。00_check_env.sh 会自动探测并告诉你该填什么。
ONOS_HOST=${ONOS_HOST:-127.0.0.1}
ONOS_OF_PORT=${ONOS_OF_PORT:-6653}
ONOS_REST_PORT=${ONOS_REST_PORT:-8181}

# ONOS 默认账号 onos/rocks；实验室那台若是 aexue/yqvdn，用环境变量覆盖：
#   export ONOS_USER=aexue ONOS_PASS=yqvdn
ONOS_USER=${ONOS_USER:-onos}
ONOS_PASS=${ONOS_PASS:-rocks}

REST="http://${ONOS_HOST}:${ONOS_REST_PORT}/onos/v1"
AUTH=(-u "${ONOS_USER}:${ONOS_PASS}")

# 很多实验机配了 http_proxy，curl 访问 127.0.0.1 也会被代理接管，
# 表现是返回 502 Bad Gateway + Proxy-Connection 头，看着像"端口被占"实际是代理。
# 两个保险：脚本内所有 curl 都带 --noproxy '*'；这里再把本地地址塞进 NO_PROXY。
LOCAL_NOPROXY="127.0.0.1,localhost,::1,${ONOS_HOST}"
export NO_PROXY="${LOCAL_NOPROXY}${NO_PROXY:+,$NO_PROXY}"
export no_proxy="$NO_PROXY"

# ---- 应用与实验参数 ----
APP_NAME=${APP_NAME:-com.synx.gwarp}
APP_COMPONENT=${APP_COMPONENT:-com.synx.gwarp.GwArpComponent}
GW_IP=${GW_IP:-10.0.0.254}        # 我们代答的"网关"IP，拓扑里没有这个主机
HOST_IP=${HOST_IP:-10.0.0.2}      # h2，同网段真实主机，交给 proxyarp 代答
GW_MAC=${GW_MAC:-00:00:00:00:00:fa}

# ---- 路径 ----
_ENV_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PROJ=${PROJ:-$(cd "$_ENV_DIR/.." && pwd)}   # 控制平面插件工程根目录 (project/control_plane/gateway_arp)
WORK=${WORK:-$HOME/gwarp}                    # Maven 编译输出工作目录
EVID=${EVID:-$HOME/sdn-evidence}             # 证据（日志 / pcap / dump-flows）落盘位置

mkdir -p "$EVID"
