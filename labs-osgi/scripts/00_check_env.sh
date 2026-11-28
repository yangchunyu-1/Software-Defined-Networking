#!/usr/bin/env bash
# 00 环境体检：把所有"能不能开始"的条件一次问完，缺什么直接告诉你补哪一条命令。
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
source "$HERE/env.sh"

pass=0; fail=0
ok()   { printf '  [ OK ] %s\n' "$*"; pass=$((pass+1)); }
bad()  { printf '  [MISS] %s\n' "$*"; fail=$((fail+1)); }
note() { printf '         %s\n' "$*"; }

echo "=============================================="
echo " 丙 · E4-1 / E4-2 环境体检"
echo "=============================================="

echo
echo "[1] 编译链（打 .oar 需要 JDK 8/11 + Maven）"
if command -v java >/dev/null 2>&1; then
  jv=$(java -version 2>&1 | head -1)
  ok "java: $jv"
  case "$jv" in
    *\"1.8*|*\"11*) : ;;
    *) note "ONOS 2.7 官方要求 JDK 11；JDK 17/21/25 编译 onos-app 常因 bnd 插件报错，建议装 openjdk-11-jdk" ;;
  esac
else
  bad "java 未安装"; note "sudo apt install -y openjdk-11-jdk"
fi
if command -v mvn >/dev/null 2>&1; then
  ok "maven: $(mvn -v 2>/dev/null | head -1)"
else
  bad "maven 未安装"; note "sudo apt install -y maven"
fi

echo
echo "[2] 数据平面（Mininet + OVS）"
command -v mn        >/dev/null 2>&1 && ok "mn: $(command -v mn)"        || { bad "mininet 未安装"; note "sudo apt install -y mininet"; }
command -v ovs-vsctl >/dev/null 2>&1 && ok "ovs-vsctl: $(command -v ovs-vsctl)" || bad "openvswitch 未安装"
command -v arping    >/dev/null 2>&1 && ok "arping 可用"                || { bad "arping 未安装"; note "sudo apt install -y iputils-arping"; }
command -v tcpdump   >/dev/null 2>&1 && ok "tcpdump 可用"               || { bad "tcpdump 未安装"; note "sudo apt install -y tcpdump"; }

echo
echo "[3] ONOS 控制平面"
probe_rest() {  # $1=host
  curl -s --noproxy "*" -m 3 "${AUTH[@]}" "http://$1:${ONOS_REST_PORT}/onos/v1/applications" -o /dev/null -w '%{http_code}' 2>/dev/null
}
c1=$(probe_rest 127.0.0.1)
if [ "$c1" = "200" ]; then
  ok "REST 127.0.0.1:${ONOS_REST_PORT} 可达（账号 ${ONOS_USER}）"
  ONOS_HOST=127.0.0.1
else
  winip=$(ip route show default 2>/dev/null | awk 'NR==1{print $3}')
  if [ -n "${winip:-}" ]; then
    c2=$(probe_rest "$winip")
    if [ "$c2" = "200" ]; then
      ok "REST 经 Windows 主机 ${winip} 可达"
      note "请执行：export ONOS_HOST=$winip  （Mininet 连 6653 也走这个 IP）"
      ONOS_HOST=$winip
    else
      bad "REST 不可达：127.0.0.1=$c1, ${winip}=$c2"
      [ "$c1" = "502" ] && note "502 + Proxy-Connection 头 = 走了 http_proxy，不是 ONOS 没起；本脚本已加 --noproxy，若仍 502 就 unset http_proxy https_proxy"
      note "先起 ONOS（见 README.md 第 2 步），或确认账号密码：export ONOS_USER=... ONOS_PASS=..."
    fi
  else
    bad "REST 不可达（127.0.0.1=$c1），且探测不到 Windows 主机 IP"
  fi
fi

if command -v nc >/dev/null 2>&1 && [ "${ONOS_HOST:-}" != "" ]; then
  if nc -z -w2 "$ONOS_HOST" "$ONOS_OF_PORT" 2>/dev/null; then
    ok "OpenFlow ${ONOS_HOST}:${ONOS_OF_PORT} 可连"
  else
    bad "OpenFlow ${ONOS_HOST}:${ONOS_OF_PORT} 不通（交换机将无法上线）"
  fi
fi

echo
echo "[4] 应用状态"
if [ "${ONOS_HOST:-}" != "" ] && [ "$(probe_rest "$ONOS_HOST")" = "200" ]; then
  st=$(curl -s --noproxy "*" -m 5 "${AUTH[@]}" "http://${ONOS_HOST}:${ONOS_REST_PORT}/onos/v1/applications/${APP_NAME}" \
        | tr ',' '\n' | grep -o '"state":"[A-Z]*"' | head -1)
  if [ -n "$st" ]; then
    ok "${APP_NAME} 已安装：${st}"
  else
    note "${APP_NAME} 尚未安装（正常，跑 01_build.sh + 02_deploy.sh 之后才会有）"
  fi
else
  note "ONOS 不可达，跳过（装完 ONOS 再跑一次本脚本即可）"
fi

echo
echo "----------------------------------------------"
printf "通过 %d 项，缺 %d 项\n" "$pass" "$fail"
if [ "$fail" -gt 0 ]; then
  echo "先把上面 [MISS] 的补齐，再继续。缺的都是 apt 一行能装的。"
  exit 1
fi
echo "环境齐了，下一步：bash scripts/01_build.sh"
