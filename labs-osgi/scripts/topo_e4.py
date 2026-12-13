#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
E4 采集器：起 1 交换机 + 3 主机，让 h1 去 ARP 一个指定 IP，把证据原样落盘。
不做任何判断 —— 对错由 10_e41.sh / 11_e42.sh 用确定性规则比对。

用法（需要 root，Mininet 的硬要求）：
  sudo python3 topo_e4.py --tag tier0 --target 10.0.0.254 --ctrl 127.0.0.1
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
    ap.add_argument('--tag', required=True, help='证据文件前缀，如 tier0 / tier3 / gw / host')
    ap.add_argument('--target', required=True, help='h1 要 ARP 的目标 IP')
    ap.add_argument('--ctrl', default='127.0.0.1')
    ap.add_argument('--ofport', type=int, default=6653)
    ap.add_argument('--restport', type=int, default=8181)
    ap.add_argument('--user', default='onos')
    ap.add_argument('--pwd', default='rocks')
    ap.add_argument('--evid', default=os.path.expanduser('~/sdn-evidence'))
    ap.add_argument('--count', type=int, default=3)
    ap.add_argument('--warm', type=int, default=3, help='预热次数，让 h2 进 host store')
    ap.add_argument('--hold', type=int, default=0,
                    help='发包后保持拓扑的秒数；0=立即销毁。设备离线时 ONOS 无法撤销 punt 规则，'
                         '故验证“停用后规则是否撤掉”必须配合本参数')
    args = ap.parse_args()

    # 实验机通常配了 http_proxy，urllib 会把 127.0.0.1 也交给代理（表现为 502），强制直连
    os.environ['no_proxy'] = os.environ['NO_PROXY'] = '*'

    os.makedirs(args.evid, exist_ok=True)
    pcap = "/tmp/e4_%s_h2.pcap" % args.tag
    if os.path.exists(pcap):
        os.remove(pcap)

    net = Mininet(controller=RemoteController, switch=OVSSwitch, build=False)
    c0 = net.addController('c0', controller=RemoteController,
                           ip=args.ctrl, port=args.ofport)
    s1 = net.addSwitch('s1', protocols='OpenFlow13')
    h1 = net.addHost('h1', ip='10.0.0.1/24', mac='00:00:00:00:00:01')
    h2 = net.addHost('h2', ip='10.0.0.2/24', mac='00:00:00:00:00:02')
    h3 = net.addHost('h3', ip='10.0.0.3/24', mac='00:00:00:00:00:03')
    for h in (h1, h2, h3):
        net.addLink(h, s1)

    net.build()
    net.start()

    try:
        if h1.cmd('command -v arping || true').strip() == '':
            raise RuntimeError("h1 里没有 arping，先 sudo apt install -y iputils-arping")

        # 等交换机在 ONOS 上线，比固定 sleep 更稳
        up = False
        for _ in range(15):
            time.sleep(2)
            try:
                if onos_devices(args.ctrl, args.restport, args.user, args.pwd):
                    up = True
                    break
            except Exception:
                pass
        print("   [topo] 交换机上线: %s (%.0fs)" % (up, 2 * (1 if up else 15)))

        # 预热：让 h2 进 host store，否则 proxyarp 无从代答
        h1.cmd('arping -c %d -w %d -I h1-eth0 10.0.0.2 2>&1 || true' % (args.warm, args.warm + 2))
        time.sleep(1)
        h1.cmd('ip neigh flush dev h1-eth0')

        # 采集
        h2.cmd('tcpdump -i h2-eth0 -nn -e -w %s arp >/dev/null 2>&1 &' % pcap)
        time.sleep(1.5)
        out = h1.cmd('arping -c %d -w %d -I h1-eth0 %s 2>&1' % (args.count, args.count + 3, args.target))
        time.sleep(1.5)
        h2.cmd('pkill -INT tcpdump 2>/dev/null; true')
        time.sleep(1)

        h1n = h1.cmd('ip neigh show dev h1-eth0 2>&1')
        flows = s1.cmd('ovs-ofctl -O OpenFlow13 dump-flows s1 2>&1')

        open(os.path.join(args.evid, "%s_h1_arping.txt" % args.tag), 'w').write(
            "target=%s count=%d\n---\n%s\n--- neigh ---\n%s" % (args.target, args.count, out, h1n))
        open(os.path.join(args.evid, "%s_flows.txt" % args.tag), 'w').write(flows)
        open(os.path.join(args.evid, "%s_meta.txt" % args.tag), 'w').write(
            "time=%s\ntarget=%s\nctrl=%s:%d\ndevices_up=%s\n"
            % (time.strftime('%F %T'), args.target, args.ctrl, args.ofport, up))

        if os.path.exists(pcap):
            os.system('chmod 644 %s' % pcap)
            os.system('cp -f %s %s/' % (pcap, args.evid))
            print("   [topo] pcap: %s (%d bytes)" % (pcap, os.path.getsize(pcap)))
        else:
            print("   [topo] 警告：没抓到 pcap，检查 tcpdump 是否可用")
        print("   [topo] 证据目录: %s" % args.evid)
        print("--- arping 输出 ---")
        print(out)

        if args.hold:
            # 保持拓扑存活，供外部（如 12_lifecycle.sh）在设备在线时检查流表撤销
            print("   [topo] 保持拓扑 %d 秒（外部可在此期间检查流表）" % args.hold)
            sys.stdout.flush()
            time.sleep(args.hold)
    finally:
        net.stop()


if __name__ == '__main__':
    main()
