"""负责人：甲（数据平面）—— 随机 15 交换机连通环图生成与 TCLink 基线导出。"""

from __future__ import annotations

import json
import os
import random

from .topology_spec import (
    DEFAULT_SWITCH_COUNT,
    RandomTopologySpec,
    normalize_edge,
    switch_sort_key,
    switch_to_dpid,
)


def generate_random_topology(
    num_switches: int = DEFAULT_SWITCH_COUNT,
    extra_edge_prob: float = 0.15,
    link_delay_range_ms: tuple[float, float] = (2.0, 20.0),
    seed: int | None = None,
) -> RandomTopologySpec:
    """生成随机连通且带环路的交换机拓扑及 Mininet TCLink 时延配置。

    参数：
        num_switches:        交换机数量，答辩默认统一为 15（S1 ~ S15）。
        extra_edge_prob:     保底生成树之外，其余节点对补边的概率。
        link_delay_range_ms: 注入 Mininet TCLink 的单向链路时延区间（ms）。
        seed:                随机种子；None 表示每次演示拓扑均动态不同。
    """
    # 步骤 1：校验参数。
    if num_switches < 3:
        raise ValueError(f"num_switches must be >= 3, got {num_switches}")
    if not 0.0 <= extra_edge_prob <= 1.0:
        raise ValueError(f"extra_edge_prob must be in [0, 1], got {extra_edge_prob}")
    lo, hi = link_delay_range_ms
    if not (0.0 < lo <= hi):
        raise ValueError(
            f"link_delay_range_ms must satisfy 0 < lo <= hi, got {link_delay_range_ms!r}"
        )
    rng = random.Random(seed)

    # 步骤 2：生成交换机列表并按自然顺序排序（S2 排在 S10 前面）。
    switches = sorted(
        (f"S{i}" for i in range(1, num_switches + 1)),
        key=switch_sort_key,
    )

    # 步骤 3：随机生成树保 100% 连通。
    #   打乱节点顺序，第 i 个节点随机连向前面 0..i-1 中的某一个，
    #   这样 N-1 条边构成一棵随机生成树，数学上保证全网连通。
    shuffled = list(switches)
    rng.shuffle(shuffled)
    edge_set: set[tuple[str, str]] = set()
    for i in range(1, len(shuffled)):
        parent = shuffled[rng.randrange(i)]
        edge_set.add(normalize_edge(shuffled[i], parent))

    # 步骤 4：随机补边造环。
    #   对树边之外的所有候选边以 extra_edge_prob 加入；
    #   若 N >= 4 且额外边不足 2 条，随机补足至至少 2 条环路边，
    #   保证拓扑既有树枝又有环路（可演示生成树探测 + 环路探测 + 多路径选路）。
    all_candidate = [
        normalize_edge(switches[i], switches[j])
        for i in range(num_switches)
        for j in range(i + 1, num_switches)
    ]
    candidates = [e for e in all_candidate if e not in edge_set]
    rng.shuffle(candidates)
    for edge in candidates:
        if rng.random() < extra_edge_prob:
            edge_set.add(edge)

    if num_switches >= 4:
        extra = [e for e in candidates if e not in edge_set]
        while len(edge_set) < (num_switches - 1) + 2 and extra:
            edge_set.add(extra.pop())

    edges = sorted(edge_set, key=lambda e: (switch_sort_key(e[0]), switch_sort_key(e[1])))

    # 步骤 5：随机选一台接入交换机 controller_switch（ONOS 单点接入 Sc）。
    controller_switch = rng.choice(switches)

    # 步骤 6：生成每条链路真实时延、排序后的邻接表与 DPID 映射。
    link_delays_ms: dict[tuple[str, str], float] = {
        edge: round(rng.uniform(lo, hi), 2) for edge in edges
    }

    adjacency: dict[str, list[str]] = {s: [] for s in switches}
    for u, v in edges:
        adjacency[u].append(v)
        adjacency[v].append(u)
    for s in switches:
        adjacency[s].sort(key=switch_sort_key)

    dpid_map = {s: switch_to_dpid(s) for s in switches}

    return RandomTopologySpec(
        switches=switches,
        edges=edges,
        adjacency=adjacency,
        controller_switch=controller_switch,
        link_delays_ms=link_delays_ms,
        dpid_map=dpid_map,
        seed=seed,
    )


def save_topology_baseline(spec: RandomTopologySpec, output_path: str) -> None:
    """将本次 Mininet TCLink 注入的拓扑与时延基线保存为 JSON（仅用于答辩现场核对误差）。"""
    # 步骤 1：将 spec 转为可 JSON 序列化字典。
    payload = {
        "switches": spec.switches,
        "controller_switch": spec.controller_switch,
        "edges": [list(e) for e in spec.edges],
        "link_delays_ms": {
            f"{u}-{v}": d for (u, v), d in spec.link_delays_ms.items()
        },
        "dpid_map": spec.dpid_map,
        "seed": spec.seed,
    }

    # 步骤 2：确保父目录存在，以 UTF-8 写入 output_path。
    parent = os.path.dirname(os.path.abspath(output_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(output_path, "w", encoding="utf-8", newline="\n") as fp:
        json.dump(payload, fp, indent=2, ensure_ascii=False)
