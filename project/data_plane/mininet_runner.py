"""负责人：甲（数据平面）—— Mininet + OVS 真实拓扑启动器。

运行方式（WSL / Linux，需要 root 权限）：
    sudo python3 -m project.data_plane --switches 15 --baseline-out /tmp/mininet_baseline.json
"""

from __future__ import annotations

import argparse
import sys

from .topology_generator import generate_random_topology, save_topology_baseline
from .topology_spec import RandomTopologySpec, switch_to_dpid


def run_mininet_topology(
    spec: RandomTopologySpec,
    controller_ip: str = "127.0.0.1",
    controller_port: int = 6653,
    baseline_out: str | None = None,
    hold_cli: bool = True,
) -> None:
    """按 RandomTopologySpec 在真实 Mininet 中创建 15 台 OVS OpenFlow 1.3 交换机并连接 ONOS。"""
    # 步骤 1：延迟导入 Mininet（避免在 Windows 侧 import 本模块报错）。
    from mininet.cli import CLI
    from mininet.link import TCLink
    from mininet.net import Mininet
    from mininet.node import OVSSwitch, RemoteController

    # 步骤 2：创建 Mininet，添加远程控制器与 OpenFlow 1.3 交换机。
    controller = RemoteController(
        "c0",
        ip=controller_ip,
        port=controller_port,
    )
    net = Mininet(controller=controller, switch=OVSSwitch, link=TCLink, autoSetMacs=True)

    try:
        net.addController(controller)

        # 逐台创建 OpenFlow 1.3 交换机（DPID 去掉 "of:" 前缀）。
        switches: dict[str, object] = {}
        for name in spec.switches:
            dpid = switch_to_dpid(name).replace("of:", "")
            switches[name] = net.addSwitch(name, dpid=dpid, protocols="OpenFlow13")

        # 步骤 3：遍历 spec.edges，用 TCLink 注入真实单向链路时延。
        for u, v in spec.edges:
            delay_ms = spec.link_delays_ms[(u, v)]
            net.addLink(
                switches[u],
                switches[v],
                cls=TCLink,
                delay=f"{delay_ms}ms",
            )

        # 步骤 4：若指定了基线导出路径，落盘本次注入的拓扑与时延基线。
        if baseline_out:
            save_topology_baseline(spec, baseline_out)
            print(f"[data_plane] 拓扑基线已导出 -> {baseline_out}")

        # 步骤 5：构建并启动网络，等待交换机连上 ONOS。
        net.build()
        net.start()

        print(f"[data_plane] 已创建 {len(spec.switches)} 台 OVS(OpenFlow13) 交换机")
        print(f"[data_plane] ONOS 接入交换机 Sc = {spec.controller_switch}")
        print(f"[data_plane] 控制器 = {controller_ip}:{controller_port}")
        print("[data_plane] 等待交换机连接 ONOS 控制器（Ctrl+C 退出）...")

        if hold_cli:
            CLI(net)
        else:
            try:
                while True:
                    import time

                    time.sleep(3600)
            except KeyboardInterrupt:
                pass
    finally:
        net.stop()


def build_arg_parser() -> argparse.ArgumentParser:
    """构造数据平面启动命令行参数。"""
    parser = argparse.ArgumentParser(
        prog="python3 -m project.data_plane",
        description="数据平面：随机 15 交换机连通环图 + Mininet/OVS TCLink 真实时延注入",
    )
    parser.add_argument(
        "--switches",
        type=int,
        default=15,
        help="交换机数量（默认: 15）",
    )
    parser.add_argument(
        "--extra-prob",
        type=float,
        default=0.15,
        help="生成树之外补边的概率（默认: 0.15）",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="随机种子；不传则每次运行生成全新拓扑",
    )
    parser.add_argument(
        "--ctrl-ip",
        type=str,
        default="127.0.0.1",
        help="ONOS 控制器 IP（默认: 127.0.0.1）",
    )
    parser.add_argument(
        "--ctrl-port",
        type=int,
        default=6653,
        help="ONOS OpenFlow 端口（默认: 6653）",
    )
    parser.add_argument(
        "--baseline-out",
        type=str,
        default="/tmp/mininet_baseline.json",
        help="TCLink 时延基线 JSON 导出路径（默认: /tmp/mininet_baseline.json）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """解析参数 -> 生成随机拓扑 -> 拉起 Mininet。"""
    args = build_arg_parser().parse_args(argv)
    spec = generate_random_topology(
        num_switches=args.switches,
        extra_edge_prob=args.extra_prob,
        seed=args.seed,
    )
    run_mininet_topology(
        spec,
        controller_ip=args.ctrl_ip,
        controller_port=args.ctrl_port,
        baseline_out=args.baseline_out,
        hold_cli=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
