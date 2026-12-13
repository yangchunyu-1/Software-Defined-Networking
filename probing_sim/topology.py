"""负责人：甲（感知与网络环境层）—— 步骤 1 随机拓扑构建、RTT 模拟与大脑桥接。

协作约定：
- 本文件只定义冻结的函数签名与实现步骤 TODO，具体逻辑由甲独立完成；
- 严禁修改函数名、参数名与返回值类型；
- 若需给乙的算法模块传拓扑，只传 GroundTruthNetwork.topology（不含真实时延）。
"""

from __future__ import annotations

from .models import (
    DEFAULT_SWITCH_COUNT,
    EdgeKey,
    GroundTruthNetwork,
    ProbePlan,
    RTTMeasurement,
    TopologyGraph,
)


def generate_random_network(
    num_switches: int = DEFAULT_SWITCH_COUNT,
    extra_edge_prob: float = 0.15,
    link_delay_range_ms: tuple[float, float] = (1.0, 20.0),
    ctrl_delay_range_ms: tuple[float, float] = (0.5, 3.0),
    seed: int | None = None,
) -> GroundTruthNetwork:
    """构建一个随机连通的交换机拓扑，并随机选择 ONOS 接入点及底层真实时延。

    参数：
        num_switches:        交换机数量，答辩默认统一为 15（S1 ~ S15）。
        extra_edge_prob:     在保底生成树之外，其余任意两台交换机间补边的概率。
        link_delay_range_ms: 单跳物理链路真实时延的随机区间（毫秒）。
        ctrl_delay_range_ms: ONOS 与接入交换机之间单向控制信道时延区间（毫秒）。
        seed:                随机种子；传 None 表示每次演示都动态生成不同拓扑。

    返回：
        GroundTruthNetwork，包含公开拓扑 TopologyGraph 与底层真实时延真值。
    """
    # TODO(甲) 步骤 1：参数校验
    #   - 校验 num_switches >= 3，否则抛出 ValueError；
    #   - 校验 0.0 <= extra_edge_prob <= 1.0；
    #   - 校验 link_delay_range_ms 与 ctrl_delay_range_ms 均为 (lo, hi) 且 0 < lo <= hi；
    #   - 使用 rng = random.Random(seed) 保证 seed=None 时每次运行随机、传 seed 时可复现。
    # TODO(甲) 步骤 2：生成交换机节点列表
    #   - 生成 ["S1", "S2", ..., f"S{num_switches}"]，并按 switch_sort_key 排序。
    # TODO(甲) 步骤 3：构造随机生成树以保证 100% 连通（无孤立节点或孤立子图）
    #   - 复制并打乱 switches 得到 shuffled；
    #   - 对 i 从 1 到 num_switches - 1，随机选一个 shuffled[:i] 中的节点与 shuffled[i] 相连；
    #   - 每条边都必须调用 normalize_edge(u, v) 归一化后加入边集合 edge_set（共 N - 1 条）。
    # TODO(甲) 步骤 4：随机补边制造环路
    #   - 枚举所有尚未加入 edge_set 的无序节点对，以概率 extra_edge_prob 加入；
    #   - 当 num_switches >= 4 且额外补边数少于 2 时，从剩余候选边中随机补足到至少 2 条，
    #     避免演示拓扑退化成没有环路的纯树结构。
    # TODO(甲) 步骤 5：随机选择 ONOS 单点接入交换机 Sc
    #   - controller_switch = rng.choice(switches)。
    # TODO(甲) 步骤 6：生成真实时延并组装返回对象
    #   - 将 edge_set 按 (switch_sort_key(u), switch_sort_key(v)) 排序为 edges；
    #   - 为每条边生成 true_link_delays_ms[edge] = round(rng.uniform(*link_delay_range_ms), 3)；
    #   - 生成 true_ctrl_delay_ms = round(rng.uniform(*ctrl_delay_range_ms), 3)；
    #   - 构建每个节点邻居均按 switch_sort_key 排序的 adjacency 字典；
    #   - 组装 TopologyGraph 和 GroundTruthNetwork 并返回。
    raise NotImplementedError("TODO(甲): 实现 generate_random_network")


def simulate_probe_rtts(
    network: GroundTruthNetwork,
    plan: ProbePlan,
    jitter_std_ms: float = 0.0,
    seed: int | None = None,
) -> list[RTTMeasurement]:
    """根据底层真实时延与乙的探测路径，模拟控制器发出并回收每个探测包的 RTT。

    物理模型：
        RTT_k = 2 * true_ctrl_delay_ms + sum(true_link_delays_ms[经过的每条链路]) + 可选高斯抖动

    参数：
        network:       底层物理网络真值对象。
        plan:          乙规划好的主动探测方案。
        jitter_std_ms: 模拟网络微秒/毫秒级抖动的高斯噪声标准差，0.0 表示无噪声理想校验。
        seed:          噪声随机种子，便于复现抖动实验。

    返回：
        按 packet_id 升序排列的 RTTMeasurement 列表。
    """
    # TODO(甲) 步骤 1：校验抖动参数与初始化随机源
    #   - 校验 jitter_std_ms >= 0.0，若为负抛出 ValueError；
    #   - 创建 rng = random.Random(seed)。
    # TODO(甲) 步骤 2：逐包校验探测路径的物理合法性
    #   - 对 plan.packets 中的每个 pkt：
    #     1) len(pkt.path) >= 3；
    #     2) pkt.path[0] == CONTROL_NODE 且 pkt.path[-1] == CONTROL_NODE；
    #     3) pkt.path[1] 与 pkt.path[-2] 都必须等于 network.topology.controller_switch
    #        （体现 ONOS 单点接入某一台交换机 Sc 的物理约束）。
    # TODO(甲) 步骤 3：累加真实 RTT
    #   - 初始 rtt = 2.0 * network.true_ctrl_delay_ms（一次 ONOS->Sc 和一次 Sc->ONOS）；
    #   - 遍历交换机跳段 pkt.path[i] -> pkt.path[i+1]（1 <= i <= len(pkt.path) - 3）：
    #     用 normalize_edge 归一化后查 network.true_link_delays_ms，不存在则抛出 ValueError；
    #     将对应单跳真实时延累加到 rtt；
    #   - 若 jitter_std_ms > 0，叠加 rng.gauss(0.0, jitter_std_ms)，并做 max(0.01, rtt) 保护。
    # TODO(甲) 步骤 4：收集 RTTMeasurement，按 packet_id 升序排序并返回。
    raise NotImplementedError("TODO(甲): 实现 simulate_probe_rtts")


def export_to_brain_graph(
    topology: TopologyGraph,
    link_delays_ms: dict[EdgeKey, float] | None = None,
) -> dict[str, dict[str, dict]]:
    """将仿真拓扑导出为兼容现有应用平面 brain/path.py 的有向邻接表。

    输出格式（与 brain/topo.py build_graph 完全一致）：
        {
            "S1": {"S2": {"sport": 1, "dport": 1, "weight": 3.45}, ...},
            ...
        }

    参数：
        topology:       公开拓扑图。
        link_delays_ms: 解算出的单跳时延表；为 None 时所有边 weight 设为 1.0（纯跳数模式），
                        传入时 weight 设为对应链路的时延毫秒值（最小时延选路模式）。
    """
    # TODO(甲) 步骤 1：为每台交换机分配确定性端口号
    #   - 遍历 topology.switches，为 topology.adjacency[u] 中按自然顺序排列的邻居 v
    #     依次编号 1, 2, ..., deg(u)，记录 port_map[(u, v)] = 端口编号。
    # TODO(甲) 步骤 2：构建双向有向邻接表
    #   - 对每个 u 和其邻居 v：
    #     sport = port_map[(u, v)]，dport = port_map[(v, u)]；
    #     当 link_delays_ms is None 时 weight = 1.0；
    #     否则用 normalize_edge(u, v) 查 link_delays_ms，缺键时抛出 KeyError；
    #     写入 graph[u][v] = {"sport": sport, "dport": dport, "weight": float(weight)}。
    # TODO(甲) 步骤 3：返回 graph。
    raise NotImplementedError("TODO(甲): 实现 export_to_brain_graph")
