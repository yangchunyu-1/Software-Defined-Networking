#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
需求上报验证拓扑：1 台交换机 + 4 台主机（10.0.0.1/2/3/4），用来跑
「无人工输入，h1 ping h4 → 插件上报 → 大脑算路下发 → ping 通」这条链路。

设计取舍：
  * 只做「起拓扑 + 执行指定命令 + 保持存活」，不做判断。判断留给外部脚本/人，
    避免把预期写进采集器（自证式验证没有价值）。
  * `--run` 可以重复给：`--run "h1:ping -c 5 -W 1 10.0.0.4"`，按顺序执行并打印原始输出。
  * `--hold` 让拓扑在命令跑完后仍存活，方便外部用 ONOS REST / docker logs 取证。

用法（需要 root）：
  sudo python3 topo_demand.py --ctrl 127.0.0.1 --hold 120 \
       --run "h1:ping -c 5 -W 1 10.0.0.4"
"""
import argparse
import base64
import json
import os
import sys
import time
import urllib.request

try:
    from mininet.net import Mininet
    from mininet.node import RemoteController, OVSSwitch
    from mininet.log import setLogLevel
except ImportError:
    sys.exit("Mininet 未安装：sudo apt install -y mininet")

setLogLevel('warning')


def onos_devices(host, port, user, pwd, timeout=2):
    url = "http://%s:%d/onos/v1/devices" % (host, port)
    req = urllib.request.Request(url)
    tok = base64.b64encode(("%s:%s" % (user, pwd)).encode()).decode()
    req.add_header("Authorization", "Basic " + tok)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode()).get("devices", [])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ctrl', default='127.0.0.1')
    ap.add_argument('--ofport', type=int, default=6653)
    ap.add_argument('--restport', type=int, default=8181)
    ap.add_argument('--user', default='karaf')
    ap.add_argument('--pwd', default='karaf')
    ap.add_argument('--hold', type=int, default=0, help='命令跑完后保持拓扑的秒数')
    ap.add_argument('--run', action='append', default=[],
                    help='在主机里执行的命令，格式 "h1:<cmd>"，可重复')
    ap.add_argument('--skip-pingall', action='store_true',
                    help='跳过预热 pingall（默认会跑，用来让 proxyarp 学到全部主机）')
    args = ap.parse_args()

    os.environ['no_proxy'] = os.environ['NO_PROXY'] = '*'

    net = Mininet(controller=RemoteController, switch=OVSSwitch, build=False)
    net.addController('c0', controller=RemoteController, ip=args.ctrl, port=args.ofport)
    s1 = net.addSwitch('s1', protocols='OpenFlow13')
    hosts = [
        net.addHost('h1', ip='10.0.0.1/24', mac='00:00:00:00:00:01'),
        net.addHost('h2', ip='10.0.0.2/24', mac='00:00:00:00:00:02'),
        net.addHost('h3', ip='10.0.0.3/24', mac='00:00:00:00:00:03'),
        net.addHost('h4', ip='10.0.0.4/24', mac='00:00:00:00:00:04'),
    ]
    for h in hosts:
        net.addLink(h, s1)

    net.build()
    net.start()

    try:
        up = False
        for _ in range(15):
            time.sleep(2)
            try:
                if onos_devices(args.ctrl, args.restport, args.user, args.pwd):
                    up = True
                    break
            except Exception:
                pass
        print("   [topo] 交换机上线: %s" % up)
        sys.stdout.flush()
        if not up:
            print("   [topo] 设备没上线，后面的判断都会失真，先查 %s:%d" % (args.ctrl, args.ofport))
            sys.stdout.flush()

        if not args.skip_pingall:
            # 只为让 hostprovider 学到 4 台主机（proxyarp 代答需要双方都在 host store），
            # 连接性由 --run 单独验证，这里不把 pingall 的成败当判据
            print("   [topo] 预热 pingall（learn hosts）...")
            sys.stdout.flush()
            out = net.pingAll(timeout='1')
            # Mininet 2.3 的 pingAll 返回丢包率(float)，老版本返回 None；两种都兼容
            print("   [topo] pingall 丢包率: %s" % (out if out is not None else "n/a"))
            sys.stdout.flush()

        for item in args.run:
            host, _, cmd = item.partition(':')
            if not cmd:
                print("   [topo] 跳过无法解析的 --run: %s" % item)
                continue
            print("   [topo] %s$ %s" % (host, cmd))
            sys.stdout.flush()
            t0 = time.time()
            out = net.get(host).cmd(cmd)
            print(out.rstrip())
            print("   [topo] (%s) 用时 %.1fs" % (host, time.time() - t0))
            sys.stdout.flush()

        print("--- ovs-ofctl dump-flows s1 ---")
        print(s1.cmd('ovs-ofctl -O OpenFlow13 dump-flows s1 2>&1').rstrip())
        sys.stdout.flush()

        if args.hold:
            print("   [topo] 保持拓扑 %d 秒（外部可查 ONOS 流表 / 插件日志）" % args.hold)
            sys.stdout.flush()
            time.sleep(args.hold)
    finally:
        net.stop()


if __name__ == '__main__':
    main()
