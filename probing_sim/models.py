"""全组共享的冻结数据结构与命名规范（已实现，禁止随意修改）。

设计要点：
1. 物理隔离「公开拓扑」与「真实时延」：
   - TopologyGraph 只包含交换机、链路、邻接表、ONOS 接入点，不含真实时延；
     乙的 planner.py 与 solver.py 只允许接收 TopologyGraph，从接口层杜绝“偷看答案”。
   - GroundTruthNetwork 在 TopologyGraph 之外封装真实链路时延与控制信道时延，
     只允许交给甲的 simulate_probe_rtts() 与丙的可选误差校验输出。
2. 统一交换机自然排序与无向边归一化：
   - 防止字典序排序把 "S10" 排在 "S2" 前面；
   - 防止 ("S1", "S2") 与 ("S2", "S1") 被当成两条不同的链路。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final

CONTROL_NODE: Final[str] = "ONOS"
DEFAULT_SWITCH_COUNT: Final[int] = 15

# 归一化后的无向链路键：保证 switch_sort_key(edge[0]) <= switch_sort_key(edge[1])
EdgeKey = tuple[str, str]


def switch_sort_key(switch_id: str) -> tuple[int, str]:
    """返回交换机编号的自然排序键，确保 S2 排在 S10 前面。"""
    if switch_id and switch_id[0] in ("S", "s") and switch_id[1:].isdigit():
        return (int(switch_id[1:]), switch_id)
    return (10**9, switch_id)


def normalize_edge(u: str, v: str) -> EdgeKey:
    """将一条无向链路的两个端点归一化为有序二元组，并拒绝自环。"""
    left = u.strip() if isinstance(u, str) else ""
    right = v.strip() if isinstance(v, str) else ""
    if not left or not right:
        raise ValueError(f"Edge endpoints must be non-empty strings: ({u!r}, {v!r})")
    if left == right:
        raise ValueError(f"Self-loop edge is not allowed: {left}")
    if switch_sort_key(left) <= switch_sort_key(right):
        return (left, right)
    return (right, left)


def switch_to_dpid(switch_id: str) -> str:
    """将逻辑交换机名转换为 ONOS OpenFlow DPID（例如 "S15" -> "of:000000000000000f"）。"""
    text = switch_id.strip() if isinstance(switch_id, str) else ""
    if not text:
        raise ValueError(f"Invalid switch_id: {switch_id!r}")
    low = text.lower()
    if low.startswith("of:") and len(low) == 19:
        int(low[3:], 16)  # 校验 16 位十六进制合法性
        return low
    if text[0] in ("S", "s") and text[1:].isdigit():
        num = int(text[1:])
        if num <= 0:
            raise ValueError(f"Switch number must be positive: {switch_id!r}")
        return f"of:{num:016x}"
    raise ValueError(f"Cannot convert switch_id to DPID: {switch_id!r}")


def dpid_to_switch(dpid: str) -> str:
    """将 ONOS OpenFlow DPID 转换为逻辑交换机名（例如 "of:000000000000000f" -> "S15"）。"""
    text = dpid.strip() if isinstance(dpid, str) else ""
    if not text:
        raise ValueError(f"Invalid dpid: {dpid!r}")
    if text[0] in ("S", "s") and text[1:].isdigit():
        num = int(text[1:])
        if num <= 0:
            raise ValueError(f"Switch number must be positive: {dpid!r}")
        return f"S{num}"
    low = text.lower()
    if low.startswith("of:") and len(low) == 19:
        num = int(low[3:], 16)
        if num <= 0:
            raise ValueError(f"DPID numeric value must be positive: {dpid!r}")
        return f"S{num}"
    raise ValueError(f"Cannot convert DPID to switch_id: {dpid!r}")


@dataclass(frozen=True)
class TopologyGraph:
    """控制器与算法模块可见的公开拓扑（不含任何真实时延）。

    字段说明：
        switches:          全部交换机列表，按自然顺序排列，例如 ["S1", ..., "S15"]。
        edges:             全部归一化无向链路列表，例如 [("S1", "S2"), ...]。
        adjacency:         邻接表 {交换机ID: [按自然顺序排列的邻居ID列表]}。
        controller_switch: 本次随机选中的 ONOS 单点接入交换机 Sc。
        seed:              本次生成所用的随机种子；None 表示每次运行完全随机。
        dpid_map:          可选真实 DPID 映射，例如 {"S1": "of:0000000000000001", ...}。
        port_map:          可选真实 OVS 出端口映射 {(u, v): u 连向 v 的端口号}。
    """

    switches: list[str]
    edges: list[EdgeKey]
    adjacency: dict[str, list[str]]
    controller_switch: str
    seed: int | None = None
    dpid_map: dict[str, str] = field(default_factory=dict)
    port_map: dict[tuple[str, str], int] = field(default_factory=dict)


@dataclass(frozen=True)
class GroundTruthNetwork:
    """底层物理网络仿真真值（仅甲的 RTT 模拟器与丙的可选校验报告可见）。

    严禁将本对象传入乙的 planner.py 或 solver.py。
    """

    topology: TopologyGraph
    true_link_delays_ms: dict[EdgeKey, float]
    true_ctrl_delay_ms: float


@dataclass(frozen=True)
class ProbePacketSpec:
    """单个控制器主动探测包（Packet-Out）的规划规格。

    字段说明：
        packet_id:   从 1 开始连续编号（1..K），对应输出中的 Packet 1、Packet 2...
        category:    探测包类型：
                     - "control_calibration": ONOS -> Sc -> ONOS 控制信道标定包
                     - "tree_branch":         沿着 BFS 生成树往返的树边探测包
                     - "fundamental_cycle":   利用非树边形成基本环路的环路探测包
        target_edge: 本包负责解锁测量的目标链路；标定包为 None。
        path:        完整转发序列，首尾必须都是 "ONOS"，且紧邻 "ONOS" 的节点必须是 Sc。
    """

    packet_id: int
    category: str
    target_edge: EdgeKey | None
    path: list[str]


@dataclass(frozen=True)
class ProbePlan:
    """乙输出的完整主动发包探测方案。"""

    controller_switch: str
    total_packets: int
    packets: list[ProbePacketSpec]
    spanning_tree_parent: dict[str, str | None]
    covered_edges: list[EdgeKey]


@dataclass(frozen=True)
class RTTMeasurement:
    """甲模拟（或真机采集）的单条探测包往返时间记录。"""

    packet_id: int
    path: list[str]
    rtt_ms: float


@dataclass(frozen=True)
class DelaySolveResult:
    """乙通过线性方程组 / 最小二乘法反解出的全网时延结果。"""

    estimated_link_delays_ms: dict[EdgeKey, float]
    estimated_ctrl_delay_ms: float
    matrix_rank: int
    num_unknowns: int
    max_residual_ms: float
