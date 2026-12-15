"""负责人：甲（数据平面）—— 随机 15 交换机连通环图生成与 TCLink 基线导出。"""

from __future__ import annotations

from .topology_spec import DEFAULT_SWITCH_COUNT, RandomTopologySpec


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
    # TODO(甲) 步骤 1：校验参数（num_switches >= 3、0 <= extra_edge_prob <= 1、0 < lo <= hi），
    #   创建 rng = random.Random(seed)。
    # TODO(甲) 步骤 2：生成 switches = ["S1", ..., f"S{num_switches}"] 并按 switch_sort_key 排序。
    # TODO(甲) 步骤 3：随机生成树保连通 —— 打乱 switches 为 shuffled，
    #   对 i in 1..N-1 将 shuffled[i] 随机连向 shuffled[:i] 中的一个节点（normalize_edge 归一化）。
    # TODO(甲) 步骤 4：随机补边造环 —— 其余候选边以概率 extra_edge_prob 加入；
    #   若 N >= 4 且额外边数 < 2，随机补足至至少 2 条环路边。
    # TODO(甲) 步骤 5：随机选一台接入交换机 controller_switch = rng.choice(switches)。
    # TODO(甲) 步骤 6：生成每条链路的 link_delays_ms[edge] = round(rng.uniform(*link_delay_range_ms), 2)、
    #   排序后的 adjacency 以及 dpid_map = {s: switch_to_dpid(s) for s in switches}，返回 RandomTopologySpec。
    raise NotImplementedError("TODO(甲): 实现 generate_random_topology")


def save_topology_baseline(spec: RandomTopologySpec, output_path: str) -> None:
    """将本次 Mininet TCLink 注入的拓扑与时延基线保存为 JSON（仅用于答辩现场核对误差）。"""
    # TODO(甲) 步骤 1：将 spec 转为可 JSON 序列化字典：
    #   - "switches": spec.switches
    #   - "controller_switch": spec.controller_switch
    #   - "edges": [list(e) for e in spec.edges]
    #   - "link_delays_ms": {f"{u}-{v}": d for (u, v), d in spec.link_delays_ms.items()}
    # TODO(甲) 步骤 2：确保父目录存在，以 UTF-8 写入 output_path（json.dump(..., indent=2, ensure_ascii=False)）。
    raise NotImplementedError("TODO(甲): 实现 save_topology_baseline")
