"""负责人：丙（控制平面插件与展示层）—— 命令行入口与全流程串联（同时支持纯 Python 仿真与真机 ONOS 桥接）。

演示运行方式：
    # 1) 纯 Python 离线仿真模式（默认）
    python3 -m probing_sim
    python3 -m probing_sim --verify --route-demo
    python3 -m probing_sim --seed 42 --jitter 0.05 --verify

    # 2) 真实 Mininet + ONOS 插件桥接模式（需先启动 Docker ONOS + Mininet 拓扑）
    python3 -m probing_sim --real-onos --route-demo
    python3 -m probing_sim --real-onos --route-demo --verify --truth-json /tmp/probe_truth.json
"""

from __future__ import annotations

import argparse
from typing import Callable

from . import onos_bridge as _onos_bridge
from . import output as _output
from . import planner as _planner
from . import solver as _solver
from . import topology as _topology
from .models import DEFAULT_SWITCH_COUNT, EdgeKey, TopologyGraph, switch_sort_key


def build_arg_parser() -> argparse.ArgumentParser:
    """构造命令行参数解析器（保留全部冻结参数，增量扩展 --real-onos 真机桥接开关）。"""
    parser = argparse.ArgumentParser(
        prog="python -m probing_sim",
        description="基于控制器主动发包 (Packet-Out) 的随机拓扑构建与链路时延测量（支持离线仿真与真机 ONOS）",
    )
    parser.add_argument(
        "--switches",
        type=int,
        default=DEFAULT_SWITCH_COUNT,
        help=f"交换机数量（仿真模式，默认: {DEFAULT_SWITCH_COUNT}）",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="随机种子；不传则每次运行生成全新拓扑 / 随机选择接入点 Sc",
    )
    parser.add_argument(
        "--extra-prob",
        type=float,
        default=0.15,
        help="生成树之外的随机补边概率（仿真模式，默认: 0.15）",
    )
    parser.add_argument(
        "--jitter",
        type=float,
        default=0.0,
        help="RTT 测量高斯噪声标准差，单位 ms（仿真模式，默认: 0.0）",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="校验模式：打印与底层真实时延的绝对误差对比列",
    )
    parser.add_argument(
        "--route-demo",
        action="store_true",
        help="选路闭环模式：额外演示与 brain/path.py 的跳数 vs 时延选路对比",
    )

    # 真机 Mininet + ONOS 控制平面插件桥接可选参数（默认关闭，完全不影响原有仿真契约）
    parser.add_argument(
        "--real-onos",
        action="store_true",
        help="真机模式：连接真实 ONOS 插件 (/onos/gwarp/probe/run) 在 Mininet OVS 拓扑上主动发包测量",
    )
    parser.add_argument(
        "--onos-url",
        type=str,
        default=_onos_bridge.DEFAULT_ONOS_URL,
        help=f"真机 ONOS 北向 REST 地址（默认: {_onos_bridge.DEFAULT_ONOS_URL}）",
    )
    parser.add_argument(
        "--onos-user",
        type=str,
        default=_onos_bridge.DEFAULT_ONOS_USER,
        help=f"真机 ONOS 用户名（默认: {_onos_bridge.DEFAULT_ONOS_USER}）",
    )
    parser.add_argument(
        "--onos-pass",
        type=str,
        default=_onos_bridge.DEFAULT_ONOS_PASS,
        help="真机 ONOS 密码（默认: rocks）",
    )
    parser.add_argument(
        "--sc",
        type=str,
        default=None,
        help="真机模式可选指定接入交换机（如 S1 或 of:0000000000000001；不传则随机选择）",
    )
    parser.add_argument(
        "--rounds",
        type=int,
        default=5,
        help="真机模式每包重复探测采样轮数，取中位数抗毛刺（默认: 5）",
    )
    parser.add_argument(
        "--truth-json",
        type=str,
        default=None,
        help="真机模式可选传入 Mininet TCLink 真值 JSON 文件路径（配合 --verify 打印真机物理误差）",
    )
    return parser


def _select_route_demo_comparison(
    public_topology: TopologyGraph,
    estimated_delays_ms: dict[EdgeKey, float],
    compare_fn: Callable[[str, str], dict] | None = None,
) -> dict:
    """优先检验首尾交换机选路；若路径无差异则自动挑选时延优化最显著的一对端点用于演示。"""
    ordered_switches = sorted(public_topology.switches, key=switch_sort_key)
    if len(ordered_switches) < 2:
        raise ValueError("Route demo requires at least 2 switches in topology")

    if compare_fn is None:
        def compare_fn(src: str, dst: str) -> dict:
            return _output.compare_hop_vs_delay_routing(
                public_topology,
                estimated_delays_ms,
                src,
                dst,
            )

    primary = compare_fn(ordered_switches[0], ordered_switches[-1])
    if primary["hop_route"] != primary["delay_route"]:
        return primary

    best = primary
    best_gain = primary["hop_route_delay_ms"] - primary["delay_route_delay_ms"]
    for i in range(len(ordered_switches)):
        for j in range(i + 1, len(ordered_switches)):
            src, dst = ordered_switches[i], ordered_switches[j]
            if src == ordered_switches[0] and dst == ordered_switches[-1]:
                continue
            candidate = compare_fn(src, dst)
            gain = candidate["hop_route_delay_ms"] - candidate["delay_route_delay_ms"]
            if candidate["hop_route"] != candidate["delay_route"] and gain > best_gain + 1e-6:
                best = candidate
                best_gain = gain
    return best


def _format_route_demo_section(comp: dict) -> str:
    """格式化应用平面 brain/path.py 跳数选路 vs 最小时延选路对比区块。"""
    hop_route = comp["hop_route"]
    delay_route = comp["delay_route"]
    hop_hops = max(0, len(hop_route) - 1)
    delay_hops = max(0, len(delay_route) - 1)
    hop_delay = comp["hop_route_delay_ms"]
    opt_delay = comp["delay_route_delay_ms"]
    saved_ms = hop_delay - opt_delay
    saved_pct = (saved_ms / hop_delay * 100.0) if hop_delay > 0 else 0.0

    lines = [
        "",
        "【附加演示：赋能应用平面 brain/path.py 选路闭环对比】",
        f"  测试通信端点      : {comp['src']} -> {comp['dst']}",
        f"  1) 按最少跳数选路 : {' -> '.join(hop_route)} "
        f"({hop_hops} 跳, 实际总时延 = {hop_delay:.3f} ms)",
        f"  2) 按最低时延选路 : {' -> '.join(delay_route)} "
        f"({delay_hops} 跳, 最低总时延 = {opt_delay:.3f} ms)",
        f"  选路时延收益      : 降低 {saved_ms:.3f} ms ({saved_pct:.1f}%)",
        "=" * 78,
    ]
    return "\n".join(lines)


def _run_real_onos_demo(args: argparse.Namespace) -> int:
    """执行真实 Mininet + ONOS 控制平面插件桥接流程。"""
    bundle = _onos_bridge.run_real_onos_probing(
        onos_url=args.onos_url,
        onos_user=args.onos_user,
        onos_pass=args.onos_pass,
        controller_switch=args.sc,
        seed=args.seed,
        rounds=args.rounds,
    )

    ground_truth = None
    if args.verify and args.truth_json:
        ground_truth = _onos_bridge.load_mininet_ground_truth(
            args.truth_json,
            bundle.topology,
            fallback_ctrl_delay_ms=bundle.result.estimated_ctrl_delay_ms,
        )

    print(
        f"[REAL-ONOS] 已从真机插件 {args.onos_url}/onos/gwarp/probe/run 完成主动发包采集 "
        f"(Sc = {bundle.topology.controller_switch} / {bundle.controller_switch_device}, "
        f"rounds = {bundle.rounds}, 耗时 = {bundle.duration_ms} ms)"
    )
    if args.verify and not args.truth_json:
        print(
            "[REAL-ONOS] 提示：真实网络本身不存在预设真值字典；如需对照明细误差列，"
            "请配合 --truth-json <Mininet TCLink 真值文件> 运行。"
        )

    report = _output.format_probing_report(
        bundle.topology,
        bundle.plan,
        bundle.measurements,
        bundle.result,
        ground_truth=ground_truth,
    )
    print(report)

    if args.route_demo:
        comparison = _select_route_demo_comparison(
            bundle.topology,
            bundle.result.estimated_link_delays_ms,
            compare_fn=lambda s, d: _onos_bridge.compare_real_routing(bundle, s, d),
        )
        print(_format_route_demo_section(comparison))

    return 0


def run_demo(argv: list[str] | None = None) -> int:
    """串联四步完整流程（默认走纯 Python 仿真；传 --real-onos 时走真实 ONOS 插件桥接）。"""
    args = build_arg_parser().parse_args(argv)
    if args.real_onos:
        return _run_real_onos_demo(args)

    ground_truth = _topology.generate_random_network(
        num_switches=args.switches,
        extra_edge_prob=args.extra_prob,
        seed=args.seed,
    )
    public_topology = ground_truth.topology

    # 严格真值隔离：只向乙的规划与解算模块传递公开的 TopologyGraph
    plan = _planner.plan_probing_paths(public_topology)
    measurements = _topology.simulate_probe_rtts(
        ground_truth,
        plan,
        jitter_std_ms=args.jitter,
        seed=args.seed,
    )
    result = _solver.solve_link_delays(public_topology, plan, measurements)

    report = _output.format_probing_report(
        public_topology,
        plan,
        measurements,
        result,
        ground_truth=ground_truth if args.verify else None,
    )
    print(report)

    if args.route_demo:
        comparison = _select_route_demo_comparison(
            public_topology,
            result.estimated_link_delays_ms,
        )
        print(_format_route_demo_section(comparison))

    return 0
