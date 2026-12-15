"""负责人：乙（核心算法与决策层）—— 步骤 2 主动发包策略规划（Python 离线校验镜像）。

说明：
- 在 Mininet + ONOS 真实环境中，同样的规划逻辑由 ONOS 插件内的 Java 类
  labs-osgi/delay/src/main/java/com/synx/delay/ProbePlanner.java 执行；
- 本文件保留完全一致的函数契约，用于无 Mininet/ONOS 环境下的快速单元测试与结果交叉核验。

硬性约束：
- 本模块所有函数只接收公开的 TopologyGraph，严禁导入或接收 GroundTruthNetwork。
- 规划目标：用最少的探测包数 K = M + 1（N 个节点、M 条无向链路）覆盖全部链路，
  并保证对应的线性方程组系数矩阵满秩可逆（唯一可解）。
"""

from __future__ import annotations

from .models import EdgeKey, ProbePlan, TopologyGraph


def build_bfs_spanning_tree(
    topology: TopologyGraph,
) -> tuple[dict[str, str | None], list[str], list[EdgeKey], list[EdgeKey]]:
    """从 ONOS 接入交换机 Sc 出发构造 BFS 最短路径生成树，并划分树边与非树边。

    返回四元组：
        (parent_map, bfs_order, tree_edges, chord_edges)
        - parent_map:  {交换机ID: 父节点ID}，根节点 Sc 的父节点为 None。
        - bfs_order:   按 BFS 访问顺序排列的交换机列表，首元素一定是 Sc。
        - tree_edges:  N - 1 条归一化树边，按被发现顺序排列。
        - chord_edges: 其余 M - (N - 1) 条非树边（弦边），按自然顺序排列。
    """
    # TODO(乙) 步骤 1：校验接入点 Sc 是否在 topology.switches 中，不在则抛出 ValueError。
    # TODO(乙) 步骤 2：使用 collections.deque 从 Sc 开始执行 BFS：
    #   - 初始化 parent_map = {Sc: None}，bfs_order = [Sc]，tree_edges = []；
    #   - 遍历邻居时按 topology.adjacency[cur] 的既有顺序（已自然排序）访问；
    #   - 首次访问到邻居 nxt 时，记录 parent_map[nxt] = cur，追加 bfs_order.append(nxt)，
    #     并用 normalize_edge(cur, nxt) 记录到 tree_edges。
    # TODO(乙) 步骤 3：连通性校验
    #   - 若 len(bfs_order) != len(topology.switches)，说明拓扑不连通，抛出 ValueError。
    # TODO(乙) 步骤 4：划分非树边 chord_edges
    #   - tree_edge_set = set(tree_edges)；
    #   - 将 topology.edges 中不在 tree_edge_set 内的边按原序收集为 chord_edges；
    #   - 返回 (parent_map, bfs_order, tree_edges, chord_edges)。
    raise NotImplementedError("TODO(乙): 实现 build_bfs_spanning_tree")


def trace_tree_path(
    parent_map: dict[str, str | None],
    root: str,
    target: str,
) -> list[str]:
    """沿着 BFS 生成树父指针回溯从根节点 root 到目标节点 target 的唯一树路径。

    示例：
        若 parent_map = {"S3": None, "S1": "S3", "S5": "S1"}，
        trace_tree_path(parent_map, "S3", "S5") -> ["S3", "S1", "S5"]。
    """
    # TODO(乙) 步骤 1：校验 target 在 parent_map 中，不在则抛出 KeyError / ValueError。
    # TODO(乙) 步骤 2：从 cur = target 循环沿 parent_map[cur] 向上走直到到达 root，
    #   - 用 visited 集合防死循环（若遇到 None 或环但仍未到达 root，抛出 ValueError）。
    # TODO(乙) 步骤 3：将收集到的节点列表反转后返回，确保首元素是 root、末元素是 target。
    raise NotImplementedError("TODO(乙): 实现 trace_tree_path")


def plan_probing_paths(topology: TopologyGraph) -> ProbePlan:
    """为当前随机拓扑规划最少且满秩的主动发包（Packet-Out）探测路径集合。

    规划策略（总包数 K = 1 + (N - 1) + (M - N + 1) = M + 1）：
        1. Packet 1（control_calibration）：ONOS -> Sc -> ONOS
           用于标定控制信道往返时延 2 * d_ctrl；
        2. Packet 2 .. N（tree_branch）：对 BFS 层序中除 Sc 外的每个节点 u，
           沿树路径往返 ONOS -> Sc -> ... -> u -> ... -> Sc -> ONOS；
           每包只引入 1 条新的树边（系数为 2）；
        3. Packet N+1 .. M+1（fundamental_cycle）：对每条非树边 (u, v)，
           沿基本环路转发 ONOS -> (Sc~>u) -> (v~>Sc) -> ONOS；
           每包只引入 1 条新的非树边（系数为 1）。

    这样排列未知数后，线性方程组系数矩阵天然是下三角满秩矩阵，det(A) = 2^N != 0。
    """
    # TODO(乙) 步骤 1：调用 build_bfs_spanning_tree(topology) 得到
    #   parent_map, bfs_order, tree_edges, chord_edges。
    # TODO(乙) 步骤 2：初始化 packets = []，next_id = 1，Sc = topology.controller_switch。
    # TODO(乙) 步骤 3：构造 Packet 1（控制信道标定包）：
    #   - category="control_calibration", target_edge=None, path=[CONTROL_NODE, Sc, CONTROL_NODE]。
    # TODO(乙) 步骤 4：构造 N - 1 个树边往返探测包（按 bfs_order[1:] 顺序）：
    #   - tree_path = trace_tree_path(parent_map, Sc, u)
    #   - full_path = [CONTROL_NODE] + tree_path + list(reversed(tree_path[:-1])) + [CONTROL_NODE]
    #   - target_edge = normalize_edge(parent_map[u], u)
    #   - category = "tree_branch"，packet_id 递增。
    # TODO(乙) 步骤 5：构造 M - (N - 1) 个非树边基本环路探测包（遍历 chord_edges）：
    #   - 对每个 chord (u, v)：
    #     path_u = trace_tree_path(parent_map, Sc, u)
    #     path_v = trace_tree_path(parent_map, Sc, v)
    #     full_path = [CONTROL_NODE] + path_u + list(reversed(path_v)) + [CONTROL_NODE]
    #     target_edge = (u, v)
    #     category = "fundamental_cycle"，packet_id 递增。
    # TODO(乙) 步骤 6：覆盖度自检与封装返回
    #   - 检查所有 target_edge（非 None）的集合等于 set(topology.edges)，否则抛出 ValueError；
    #   - covered_edges 排序为 list(sorted(set(...), key=...))；
    #   - 返回 ProbePlan(controller_switch=Sc, total_packets=len(packets), packets=packets,
    #                    spanning_tree_parent=parent_map, covered_edges=covered_edges)。
    raise NotImplementedError("TODO(乙): 实现 plan_probing_paths")
