"""负责人：甲（数据平面）—— Mininet + OVS 真实拓扑启动器。

运行方式（WSL / Linux，需要 root 权限）：
    sudo python3 -m project.data_plane --switches 15 --baseline-out /tmp/mininet_baseline.json
"""

from __future__ import annotations

import argparse
import sys

from .topology_generator import generate_random_topology, save_topology_baseline
from .topology_mutator import plan_disturbance_sequence, run_disturbance_once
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


def run_topology_with_disturbance(
    spec: RandomTopologySpec,
    controller_ip: str = "127.0.0.1",
    controller_port: int = 6653,
    baseline_out: str | None = None,
    rounds: int = 3,
    down_seconds: float = 8.0,
    up_seconds: float = 5.0,
    seed: int | None = None,
) -> None:
    """拉起 Mininet 后进入非 CLI 存活，并后台反复断链/恢复压测断链重算。

    与 run_mininet_topology 的区别：不进入交互式 CLI，改由扰动循环控制存活时长；
    扰动在后台线程执行，主线程 sleep 保持拓扑存活，Ctrl+C 退出后统一 net.stop()。
    """
    import threading
    import time

    from mininet.link import TCLink
    from mininet.net import Mininet
    from mininet.node import OVSSwitch, RemoteController

    controller = RemoteController("c0", ip=controller_ip, port=controller_port)
    net = Mininet(controller=controller, switch=OVSSwitch, link=TCLink, autoSetMacs=True)

    try:
        net.addController(controller)
        switches: dict[str, object] = {}
        for name in spec.switches:
            dpid = switch_to_dpid(name).replace("of:", "")
            switches[name] = net.addSwitch(name, dpid=dpid, protocols="OpenFlow13")
        for u, v in spec.edges:
            delay_ms = spec.link_delays_ms[(u, v)]
            net.addLink(switches[u], switches[v], cls=TCLink, delay=f"{delay_ms}ms")

        if baseline_out:
            save_topology_baseline(spec, baseline_out)
            print(f"[data_plane] 拓扑基线已导出 -> {baseline_out}")

        net.build()
        net.start()
        print(f"[data_plane] 已创建 {len(spec.switches)} 台 OVS，Sc = {spec.controller_switch}")
        print("[data_plane] 等待 ONOS 收敛后开始断链扰动（Ctrl+C 退出）...")
        time.sleep(10.0)  # 给 ONOS LLDP 收敛留出时间

        t = threading.Thread(
            target=run_disturbance_loop,
            args=(net, spec, rounds, down_seconds, up_seconds, seed),
            daemon=True,
        )
        t.start()
        try:
            while t.is_alive():
                time.sleep(1.0)
        except KeyboardInterrupt:
            print("[data_plane] 收到 Ctrl+C，退出扰动压测")
    finally:
        net.stop()


def run_disturbance_loop(
    net,
    spec: RandomTopologySpec,
    rounds: int,
    down_seconds: float,
    up_seconds: float,
    seed: int | None = None,
) -> None:
    """在运行中的 Mininet 上按计划反复「断环路边 -> 恢复」，用于压测断链重算。

    每次断链持续时间（down_seconds）应大于应用平面 poll_loop 的轮询间隔（默认 5s），
    否则 diff 可能来不及捕获 edges_removed 就恢复了。
    """
    plan = plan_disturbance_sequence(
        spec,
        rounds=rounds,
        down_seconds=down_seconds,
        up_seconds=up_seconds,
        seed=seed,
    )
    if not plan:
        print("[data_plane] 拓扑无环路边，无法执行安全断链扰动（断桥边会导致不可达）")
        return
    print(f"[data_plane] 开始拓扑扰动：共 {len(plan)} 轮（每轮断一条非桥边）")
    for item in plan:
        run_disturbance_once(net, item["edge"], item["down_seconds"], item["up_seconds"])
    print("[data_plane] 拓扑扰动结束")


def run_topology_break_link(
    spec: RandomTopologySpec,
    controller_ip: str = "127.0.0.1",
    controller_port: int = 6653,
    baseline_out: str | None = None,
    break_edge: tuple[str, str] | None = None,
    seed: int | None = None,
) -> None:
    """拉起 Mininet 后**直接断掉一条链路并保持 down**（不自动恢复），拓扑持续存活。

    break_edge 为 None 时随机挑一条非桥边（保证断后仍连通，能测到换路成功）。
    断链后主线程 sleep 保持拓扑存活，Ctrl+C 退出后 net.stop()。
    """
    import random
    import time

    from mininet.link import TCLink
    from mininet.net import Mininet
    from mininet.node import OVSSwitch, RemoteController

    from .topology_mutator import break_link, pick_mutable_edge

    controller = RemoteController("c0", ip=controller_ip, port=controller_port)
    net = Mininet(controller=controller, switch=OVSSwitch, link=TCLink, autoSetMacs=True)

    try:
        net.addController(controller)
        switches: dict[str, object] = {}
        for name in spec.switches:
            dpid = switch_to_dpid(name).replace("of:", "")
            switches[name] = net.addSwitch(name, dpid=dpid, protocols="OpenFlow13")
        for u, v in spec.edges:
            delay_ms = spec.link_delays_ms[(u, v)]
            net.addLink(switches[u], switches[v], cls=TCLink, delay=f"{delay_ms}ms")

        if baseline_out:
            save_topology_baseline(spec, baseline_out)
            print(f"[data_plane] 拓扑基线已导出 -> {baseline_out}")

        net.build()
        net.start()
        print(f"[data_plane] 已创建 {len(spec.switches)} 台 OVS，Sc = {spec.controller_switch}")
        print("[data_plane] 等待 ONOS 收敛后断链（Ctrl+C 退出）...")
        time.sleep(10.0)

        edge = break_edge
        if edge is None:
            edge = pick_mutable_edge(spec, random.Random(seed))
        if edge is None:
            print("[data_plane] 拓扑无环路边，无安全可断的链路，保持存活")
        else:
            edge = tuple(sorted(edge, key=spec.switches.index))
            break_link(net, edge)

        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            print("[data_plane] 收到 Ctrl+C，退出")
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
    parser.add_argument(
        "--disturb",
        action="store_true",
        help="启动后主动随机断链/恢复（断环路边）压测应用平面断链重算",
    )
    parser.add_argument(
        "--disturb-rounds",
        type=int,
        default=3,
        help="断链扰动轮数（默认: 3）",
    )
    parser.add_argument(
        "--disturb-down",
        type=float,
        default=8.0,
        help="每次断链持续时间秒（默认: 8.0，需大于应用平面轮询间隔 5s）",
    )
    parser.add_argument(
        "--disturb-up",
        type=float,
        default=5.0,
        help="每次恢复后等待秒（默认: 5.0）",
    )
    parser.add_argument(
        "--break-edge",
        type=str,
        default=None,
        help="直接断掉并保持 down 的链路，格式 S3-S7；不自动恢复",
    )
    parser.add_argument(
        "--break-random",
        action="store_true",
        help="直接断掉一条随机非桥边并保持 down（不自动恢复），用于观察断链重算",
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

    # 解析 --break-edge 的 "S3-S7" 格式为有序边元组（须是 spec 里真实存在的边）。
    break_edge: tuple[str, str] | None = None
    if args.break_edge:
        if "-" not in args.break_edge:
            build_arg_parser().error("--break-edge 需形如 S3-S7")
        u, v = args.break_edge.split("-", 1)
        edge = (u.strip(), v.strip())
        # 归一化为 spec.edges 里的有序形式，校验存在性。
        edge_set = {e for e in spec.edges}
        break_edge = edge if edge in edge_set else (v.strip(), u.strip())
        if break_edge not in edge_set:
            build_arg_parser().error(
                f"--break-edge {args.break_edge} 不是本次拓扑里的链路"
            )

    if args.break_edge or args.break_random:
        run_topology_break_link(
            spec,
            controller_ip=args.ctrl_ip,
            controller_port=args.ctrl_port,
            baseline_out=args.baseline_out,
            break_edge=break_edge,
            seed=args.seed,
        )
    elif args.disturb:
        run_topology_with_disturbance(
            spec,
            controller_ip=args.ctrl_ip,
            controller_port=args.ctrl_port,
            baseline_out=args.baseline_out,
            rounds=args.disturb_rounds,
            down_seconds=args.disturb_down,
            up_seconds=args.disturb_up,
            seed=args.seed,
        )
    else:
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
