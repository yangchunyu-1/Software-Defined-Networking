"""负责人：甲（感知与网络环境层）—— 步骤 1 随机拓扑构建、Mininet 真实组网与北向拉取。

在 Mininet + ONOS 2.7.0 真实环境下：
- generate_random_network(): 生成 15 交换机随机连通拓扑、ONOS 接入点 Sc、dpid_map、port_map，
  以及将通过 Mininet TCLink(delay=...) 注入内核的真实链路时延。
- run_mininet_topology():    在 WSL/Linux 中真实拉起 15 台 OVS 交换机并连接远程 ONOS 控制器。
- fetch_onos_delay_report(): 从 ONOS 插件北向接口 GET /onos/delay/report 拉取实测报告。
- simulate_probe_rtts():     保留用于无 Mininet/ONOS 环境下的离线算法自测。
- export_to_brain_graph():   优先使用真实 port_map / dpid_map 导出给 brain/path.py。

协作约定：
- 本文件只定义冻结的函数签名与实现步骤 TODO，具体逻辑由甲独立完成；
- 严禁修改函数名、参数名与返回值类型；
- 若需给乙的算法模块传拓扑，只传 GroundTruthNetwork.topology（不含真实时延）。
"""

from __future__ import annotations

from .models import (
    DEFAULT_SWITCH_COUNT,
    DelaySolveResult,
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
    #   - 构建 dpid_map = {s: switch_to_dpid(s) for s in switches}；
    #   - 构建确定性 port_map：按 edges 顺序为两端交换机递增分配端口号（1, 2, ...），
    #     保证与 Mininet addLink 顺序一致（真实运行后以 ONOS /links 返回的端口为准）；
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
    # TODO(甲) 步骤 1：为每台交换机确定端口号
    #   - 若 topology.port_map 已填充（来自真实 ONOS /links 或 Mininet），直接优先使用；
    #   - 否则遍历 topology.switches，为 topology.adjacency[u] 中按自然顺序排列的邻居 v
    #     依次编号 1, 2, ..., deg(u)，记录 port_map[(u, v)] = 端口编号。
    # TODO(甲) 步骤 2：构建双向有向邻接表
    #   - 节点键使用 topology.dpid_map.get(u, u)（真实模式下为 of:0000...，离线模式下为 S1..S15）；
    #   - 对每个 u 和其邻居 v：
    #     sport = port_map[(u, v)]，dport = port_map[(v, u)]；
    #     当 link_delays_ms is None 时 weight = 1.0；
    #     否则用 normalize_edge(u, v) 查 link_delays_ms，缺键时抛出 KeyError；
    #     写入 graph[node_u][node_v] = {"sport": sport, "dport": dport, "weight": float(weight)}。
    # TODO(甲) 步骤 3：返回 graph。
    raise NotImplementedError("TODO(甲): 实现 export_to_brain_graph")


def run_mininet_topology(
    network: GroundTruthNetwork,
    controller_ip: str = "127.0.0.1",
    controller_port: int = 6653,
    ground_truth_out: str | None = None,
    hold_cli: bool = True,
) -> None:
    """在真实 Mininet + OVS 环境中拉起 15 交换机随机拓扑，并注入真实 TCLink 时延。

    参数：
        network:          由 generate_random_network() 生成的随机拓扑与真实时延配置。
        controller_ip:    远程 ONOS 控制器 IP（WSL Docker Desktop 环境下可能需填宿主 IP）。
        controller_port:  OpenFlow 南向端口（ONOS 默认 6653）。
        ground_truth_out: 可选输出 JSON 路径，保存本次 TCLink 真值供 --verify-file 核对；
                          ONOS 插件绝不读取该文件。
        hold_cli:         为 True 时进入 Mininet CLI 等待演示，退出时自动 net.stop() 清理。
    """
    # TODO(甲) 步骤 1：在函数内部延迟导入 Mininet 组件（避免 Windows 侧 import topology.py 报错）：
    #   - from mininet.net import Mininet
    #   - from mininet.node import RemoteController, OVSSwitch
    #   - from mininet.link import TCLink
    #   - from mininet.cli import CLI
    # TODO(甲) 步骤 2：创建 Mininet 实例并添加 RemoteController 与 15 台 OpenFlow13 交换机：
    #   - 对每个 s in network.topology.switches：
    #     dpid = switch_to_dpid(s).replace("of:", "")（去掉 of: 前缀，保留 16 位十六进制）；
    #     net.addSwitch(s.lower(), dpid=dpid, protocols="OpenFlow13")。
    # TODO(甲) 步骤 3：按 network.topology.edges 逐条调用 TCLink 注入真实内核链路时延：
    #   - delay_ms = network.true_link_delays_ms[edge]
    #   - net.addLink(sw_u, sw_v, cls=TCLink, delay=f"{delay_ms}ms")。
    # TODO(甲) 步骤 4：若 ground_truth_out 非空，将 edges、true_link_delays_ms、controller_switch
    #   写成 JSON 文件落盘（供丙在演示终端做真值误差比对）。
    # TODO(甲) 步骤 5：net.build(); net.start()，轮询 ONOS REST /onos/v1/devices 与 /onos/v1/links
    #   直至全部 15 台交换机 online 且双向 ACTIVE 链路数 == 2 * len(edges)。
    # TODO(甲) 步骤 6：在 try/finally 中：若 hold_cli 为 True 调用 CLI(net)，否则循环等待 KeyboardInterrupt；
    #   finally 中必须调用 net.stop() 清理虚拟网卡。
    raise NotImplementedError("TODO(甲): 实现 run_mininet_topology")


def fetch_onos_delay_report(
    onos_url: str = "http://127.0.0.1:8181",
    auth: tuple[str, str] = ("karaf", "karaf"),
    trigger_probe: bool = False,
) -> tuple[TopologyGraph, ProbePlan, list[RTTMeasurement], DelaySolveResult]:
    """从 ONOS 插件 com.synx.delay 的北向 REST 接口拉取实测拓扑、探测路径、RTT 与解算时延。

    对应端点：
        - trigger_probe=True  -> POST {onos_url}/onos/delay/probe
        - trigger_probe=False -> GET  {onos_url}/onos/delay/report
    """
    # TODO(甲) 步骤 1：绕过本机 HTTP 代理（设置 urllib ProxyHandler({}) 或 no_proxy='*'），
    #   拼接 BasicAuth 请求头（默认 karaf:karaf）。
    # TODO(甲) 步骤 2：若 trigger_probe 为 True，发 POST /onos/delay/probe 触发控制器立即发包并拿返回 JSON；
    #   否则发 GET /onos/delay/report 拉取最新周期测量结果。
    # TODO(甲) 步骤 3：解析 JSON 中的 topology / plan / measurements / result 字段，
    #   统一使用 dpid_to_switch 与 normalize_edge 还原为冻结数据类四元组并返回：
    #   (TopologyGraph, ProbePlan, list[RTTMeasurement], DelaySolveResult)。
    # TODO(甲) 步骤 4：若 HTTP 非 2xx 或 JSON 缺少必需字段，抛出 RuntimeError 并带上状态码与响应片段。
    raise NotImplementedError("TODO(甲): 实现 fetch_onos_delay_report")
