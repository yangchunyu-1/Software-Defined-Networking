"""负责人：丙（控制平面插件与展示层）—— 步骤 4 结构化答辩输出与选路对比。

输出要求严格对齐老师指定的三类必显信息：
1. 发包总数与依次编号（Packet 1、Packet 2……）
2. 每条探测路径的完整交换机序列与实测 RTT（ONOS -> Sx -> ... -> ONOS, RTTk = ... ms）
3. 全网每一对相邻交换机之间的单条链路时延（link_delay(Si, Sj) = ... ms）
"""

from __future__ import annotations

import __future__
from pathlib import Path
import sys
import types

from . import topology as _topology
from .models import (
    CONTROL_NODE,
    DelaySolveResult,
    EdgeKey,
    GroundTruthNetwork,
    ProbePlan,
    RTTMeasurement,
    TopologyGraph,
    normalize_edge,
    switch_sort_key,
)

_CATEGORY_LABELS: dict[str, str] = {
    "control_calibration": "控制信道标定包",
    "tree_branch": "BFS 树边往返包",
    "fundamental_cycle": "非树边基本环路包",
}


def _load_brain_dijkstra():
    """加载应用平面 project/application_plane/path.py（兼容旧 brain/path.py）中的 dijkstra 函数。

    兼容说明：
    1. 优先从上级目录 project/application_plane/path.py 加载，同时兼容旧版 brain/path.py；
    2. path.py 使用了 Python 3.10+ 的 `dict | None` 注解但未声明 `from __future__ import annotations`；
       在不修改 path.py 任何一行代码的前提下，当运行环境为 Python 3.9 时自动启用 annotations 编译标志加载原文件。
    """
    app_plane_dir = Path(__file__).resolve().parent.parent
    candidate_paths = [
        ("path", app_plane_dir / "path.py", app_plane_dir),
        ("brain.path", app_plane_dir / "brain" / "path.py", app_plane_dir),
    ]
    for mod_name, path_py, sys_dir in candidate_paths:
        if not path_py.is_file():
            continue
        sys_dir_str = str(sys_dir)
        if sys_dir_str not in sys.path:
            sys.path.insert(0, sys_dir_str)
        try:
            mod = __import__(mod_name, fromlist=["dijkstra"])
            return mod.dijkstra
        except TypeError:
            source = path_py.read_text(encoding="utf-8")
            code = compile(
                source,
                str(path_py),
                "exec",
                flags=__future__.annotations.compiler_flag,
                dont_inherit=True,
            )
            module = types.ModuleType(mod_name)
            module.__file__ = str(path_py)
            exec(code, module.__dict__)
            sys.modules[mod_name] = module
            return module.dijkstra
    raise ModuleNotFoundError("Cannot locate application_plane/path.py or brain/path.py")


def _normalize_delay_map(delay_map: dict[EdgeKey, float]) -> dict[EdgeKey, float]:
    """将时延字典的边键统一归一化，确保无向边查询方向无关。"""
    return {
        normalize_edge(u, v): float(delay)
        for (u, v), delay in delay_map.items()
    }


def format_probing_report(
    topology: TopologyGraph,
    plan: ProbePlan,
    measurements: list[RTTMeasurement],
    result: DelaySolveResult,
    ground_truth: GroundTruthNetwork | None = None,
) -> str:
    """生成可直接用于答辩现场终端演示的结构化报告字符串。

    参数：
        topology:     公开拓扑图（交换机、链路、ONOS 接入点 Sc）。
        plan:         乙生成的探测方案。
        measurements: 甲模拟的 RTT 集合。
        result:       乙反解出的全网链路时延结果。
        ground_truth: 可选底层真值；仅在校验模式（--verify）下传入，用来展示误差对比。
    """
    meas_by_id: dict[int, RTTMeasurement] = {}
    for meas in measurements:
        if meas.packet_id in meas_by_id:
            raise ValueError(f"Duplicate RTTMeasurement packet_id: {meas.packet_id}")
        meas_by_id[meas.packet_id] = meas

    ordered_packets = sorted(plan.packets, key=lambda pkt: pkt.packet_id)
    for pkt in ordered_packets:
        if pkt.packet_id not in meas_by_id:
            raise ValueError(f"Missing RTTMeasurement for Packet {pkt.packet_id}")

    ordered_switches = sorted(topology.switches, key=switch_sort_key)
    ordered_edges = sorted(
        (normalize_edge(u, v) for u, v in topology.edges),
        key=lambda edge: (switch_sort_key(edge[0]), switch_sort_key(edge[1])),
    )
    est_delays = _normalize_delay_map(result.estimated_link_delays_ms)
    true_delays = (
        _normalize_delay_map(ground_truth.true_link_delays_ms)
        if ground_truth is not None
        else None
    )

    if ordered_switches:
        switch_span = f"{len(ordered_switches)} 台 ({ordered_switches[0]} ~ {ordered_switches[-1]})"
    else:
        switch_span = "0 台"
    seed_desc = "None (动态随机生成)" if topology.seed is None else str(topology.seed)

    calib_count = sum(1 for p in ordered_packets if p.category == "control_calibration")
    tree_count = sum(1 for p in ordered_packets if p.category == "tree_branch")
    cycle_count = sum(1 for p in ordered_packets if p.category == "fundamental_cycle")

    lines: list[str] = []
    sep_major = "=" * 78
    sep_minor = "-" * 78

    # 步骤 1：【拓扑概览】区块
    lines.append(sep_major)
    lines.append("SDN 控制器主动发包 (Packet-Out) 链路时延测量报告")
    lines.append(sep_major)
    lines.append("【拓扑概览】")
    lines.append(f"  交换机规模        : {switch_span}")
    lines.append(f"  无向物理链路总数  : M = {len(ordered_edges)} 条")
    lines.append(f"  ONOS 单点接入位置 : Sc = {topology.controller_switch}")
    lines.append(f"  随机种子 (seed)   : {seed_desc}")
    lines.append("")

    # 步骤 2：【输出一：发包总数与编号】区块
    lines.append(sep_minor)
    lines.append("【输出一：发包总数与编号】")
    lines.append(
        f"  主动探测发包总数  : K = {plan.total_packets} 个 "
        f"(标定包 {calib_count} + 树边包 {tree_count} + 环路包 {cycle_count})"
    )
    for pkt in ordered_packets:
        label = _CATEGORY_LABELS.get(pkt.category, pkt.category)
        if pkt.target_edge is None:
            target_desc = f"{CONTROL_NODE} <-> {plan.controller_switch}"
        else:
            norm_target = normalize_edge(pkt.target_edge[0], pkt.target_edge[1])
            target_desc = f"({norm_target[0]}, {norm_target[1]})"
        lines.append(f"  Packet {pkt.packet_id}: [{label}] 目标 = {target_desc}")
    lines.append("")

    # 步骤 3：【输出二：每条探测路径与实测 RTT】区块
    lines.append(sep_minor)
    lines.append("【输出二：每条探测路径与实测 RTT】")
    for pkt in ordered_packets:
        meas = meas_by_id[pkt.packet_id]
        path_str = " -> ".join(pkt.path)
        lines.append(
            f"  Packet {pkt.packet_id}: {path_str}    "
            f"RTT{pkt.packet_id} = {meas.rtt_ms:.3f} ms"
        )
    lines.append("")

    # 步骤 4：【输出三：全网单条链路时延解算结果】区块
    lines.append(sep_minor)
    lines.append("【输出三：全网单条链路时延解算结果】")
    rank_state = (
        "满秩唯一可解"
        if result.matrix_rank == result.num_unknowns
        else "秩亏（欠定）"
    )
    lines.append(
        f"  方程组满秩校验    : rank = {result.matrix_rank} / {result.num_unknowns} ({rank_state})"
    )
    lines.append(f"  最大方程残差      : max_residual = {result.max_residual_ms:.6f} ms")

    ctrl_line = (
        f"  ctrl_delay({CONTROL_NODE}, {topology.controller_switch}) = "
        f"{result.estimated_ctrl_delay_ms:.3f} ms"
    )
    if ground_truth is not None:
        ctrl_err = abs(result.estimated_ctrl_delay_ms - ground_truth.true_ctrl_delay_ms)
        ctrl_line += (
            f"    | 真值 = {ground_truth.true_ctrl_delay_ms:.3f} ms "
            f"| 绝对误差 = {ctrl_err:.6f} ms"
        )
    lines.append(ctrl_line)
    lines.append("")

    abs_errors: list[float] = []
    for edge in ordered_edges:
        if edge not in est_delays:
            raise KeyError(f"Missing estimated delay for edge {edge}")
        est_val = est_delays[edge]
        line = f"  link_delay({edge[0]}, {edge[1]}) = {est_val:.3f} ms"
        if true_delays is not None:
            if edge not in true_delays:
                raise KeyError(f"Missing ground-truth delay for edge {edge}")
            true_val = true_delays[edge]
            err = abs(est_val - true_val)
            abs_errors.append(err)
            line += f"    | 真值 = {true_val:.3f} ms | 绝对误差 = {err:.6f} ms"
        lines.append(line)

    if abs_errors:
        max_err = max(abs_errors)
        mean_err = sum(abs_errors) / len(abs_errors)
        lines.append("")
        lines.append(
            f"  [误差校验汇总] 链路最大绝对误差 = {max_err:.6f} ms | "
            f"平均绝对误差 = {mean_err:.6f} ms"
        )

    lines.append(sep_major)
    return "\n".join(lines)


def compare_hop_vs_delay_routing(
    topology: TopologyGraph,
    estimated_delays_ms: dict[EdgeKey, float],
    src_switch: str,
    dst_switch: str,
) -> dict:
    """将解算出的时延权重导入应用平面 brain/path.py，对比「按跳数」与「按时延」选路差异。

    返回字典固定键名：
        {
            "src": src_switch,
            "dst": dst_switch,
            "hop_route": list[str],
            "hop_route_delay_ms": float,
            "delay_route": list[str],
            "delay_route_delay_ms": float,
        }
    """
    dijkstra = _load_brain_dijkstra()
    normalized_delays = _normalize_delay_map(estimated_delays_ms)

    hop_graph = _topology.export_to_brain_graph(topology, None)
    delay_graph = _topology.export_to_brain_graph(topology, normalized_delays)

    if src_switch not in hop_graph or dst_switch not in hop_graph:
        raise ValueError(
            f"Switch endpoint not found in exported hop graph: ({src_switch!r}, {dst_switch!r})"
        )
    if src_switch not in delay_graph or dst_switch not in delay_graph:
        raise ValueError(
            f"Switch endpoint not found in exported delay graph: ({src_switch!r}, {dst_switch!r})"
        )

    hop_res = dijkstra(hop_graph, src_switch, dst_switch)
    delay_res = dijkstra(delay_graph, src_switch, dst_switch)
    if hop_res is None or delay_res is None:
        raise ValueError(
            f"No reachable route between {src_switch} and {dst_switch}"
        )

    hop_route = list(hop_res["path"])
    delay_route = list(delay_res["path"])

    hop_route_delay_ms = 0.0
    for idx in range(len(hop_route) - 1):
        edge = normalize_edge(hop_route[idx], hop_route[idx + 1])
        if edge not in normalized_delays:
            raise KeyError(f"Missing estimated delay for route hop {edge}")
        hop_route_delay_ms += normalized_delays[edge]

    delay_route_delay_ms = float(delay_res["cost"])

    return {
        "src": src_switch,
        "dst": dst_switch,
        "hop_route": hop_route,
        "hop_route_delay_ms": float(hop_route_delay_ms),
        "delay_route": delay_route,
        "delay_route_delay_ms": delay_route_delay_ms,
    }
