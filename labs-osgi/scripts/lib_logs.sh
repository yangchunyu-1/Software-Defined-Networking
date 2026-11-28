#!/usr/bin/env bash
# 抓 ONOS 日志里的 GwArp 行。三种来源按优先级尝试：环境变量 → docker 容器 → karaf 文件。
grab_gwarp_logs() {  # $1 = 输出文件
  local out="$1"
  : > "$out"
  if [ -n "${ONOS_LOG_FILE:-}" ] && [ -r "${ONOS_LOG_FILE}" ]; then
    grep -a "GwArp" "$ONOS_LOG_FILE" | tail -300 > "$out"; return
  fi
  local c
  c=$(docker ps --format '{{.Names}}' 2>/dev/null | grep -i onos | head -1)
  if [ -n "${c:-}" ]; then
    docker logs --tail 1200 "$c" 2>&1 | grep -a "GwArp" | tail -300 > "$out"; return
  fi
  local f
  for f in "$HOME/onos/karaf/log/karaf.log" /opt/onos/log/karaf.log "$HOME/onos/log/karaf.log"; do
    if [ -r "$f" ]; then grep -a "GwArp" "$f" | tail -300 > "$out"; return; fi
  done
}
