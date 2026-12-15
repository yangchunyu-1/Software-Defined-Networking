"""数据平面冻结数据结构与交换机命名规范（已实现，禁止随意修改）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final

DEFAULT_SWITCH_COUNT: Final[int] = 15

# 归一化后的无向链路键：保证 switch_sort_key(edge[0]) <= switch_sort_key(edge[1])
EdgeKey = tuple[str, str]


def switch_sort_key(switch_id: str) -> tuple[int, str]:
    """返回交换机自然排序键，确保 S2 排在 S10 前面。"""
    if switch_id and switch_id[0] in ("S", "s") and switch_id[1:].isdigit():
        return (int(switch_id[1:]), switch_id)
    return (10**9, switch_id)


def normalize_edge(u: str, v: str) -> EdgeKey:
    """将无向链路两个端点归一化为有序二元组，并拒绝自环。"""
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
    """将逻辑交换机名转为 ONOS OpenFlow DPID（如 "S15" -> "of:000000000000000f"）。"""
    text = switch_id.strip() if isinstance(switch_id, str) else ""
    if not text:
        raise ValueError(f"Invalid switch_id: {switch_id!r}")
    low = text.lower()
    if low.startswith("of:") and len(low) == 19:
        int(low[3:], 16)
        return low
    if text[0] in ("S", "s") and text[1:].isdigit():
        num = int(text[1:])
        if num <= 0:
            raise ValueError(f"Switch number must be positive: {switch_id!r}")
        return f"of:{num:016x}"
    raise ValueError(f"Cannot convert switch_id to DPID: {switch_id!r}")


def dpid_to_switch(dpid: str) -> str:
    """将 ONOS OpenFlow DPID 转为逻辑交换机名（如 "of:000000000000000f" -> "S15"）。"""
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
class RandomTopologySpec:
    """传递给 Mininet 的 15 交换机随机拓扑配置与 TCLink 时延基线。

    字段说明：
        switches:          全部交换机列表，例如 ["S1", ..., "S15"]。
        edges:             归一化无向链路列表，例如 [("S1", "S2"), ...]。
        adjacency:         邻接表 {交换机ID: [按自然顺序排列的邻居ID]}。
        controller_switch: 随机指定的 ONOS 主动探测接入交换机 Sc。
        link_delays_ms:    注入 Mininet TCLink(delay="Xms") 的每条链路真实单向时延（ms）。
        dpid_map:          交换机到 OpenFlow DPID 映射 {"S1": "of:0000000000000001", ...}。
        seed:              随机种子；None 表示每次运行生成全新拓扑。
    """

    switches: list[str]
    edges: list[EdgeKey]
    adjacency: dict[str, list[str]]
    controller_switch: str
    link_delays_ms: dict[EdgeKey, float]
    dpid_map: dict[str, str] = field(default_factory=dict)
    seed: int | None = None
