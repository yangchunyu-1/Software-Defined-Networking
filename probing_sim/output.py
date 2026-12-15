"""负责人：丙（控制平面插件与展示层）—— 步骤 4 结构化答辩输出与选路对比。

在 Mininet + ONOS 真实环境下：
- 本模块消费从 ONOS 插件北向 REST 接口 GET /onos/delay/report 拉回的实测数据；
- 输出要求严格对齐老师指定的三类必显信息：
  1. 发包总数与依次编号（Packet 1、Packet 2……）
  2. 每条探测路径的完整交换机序列与实测 RTT（ONOS -> Sx -> ... -> ONOS, RTTk = ... ms）
  3. 全网每一对相邻交换机之间的单条链路时延（link_delay(Si, Sj) = ... ms）
- 若通过 --verify-file 传入 Mininet TCLink 真值，则并列打印核对误差。
"""

from __future__ import annotations

from .models import (
    DelaySolveResult,
    EdgeKey,
    GroundTruthNetwork,
    ProbePlan,
    RTTMeasurement,
    TopologyGraph,
)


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
    # TODO(丙) 步骤 1：拼接【拓扑概览】区块
    #   - 交换机数量与范围（例如 15 台：S1 ~ S15）；
    #   - 随机生成的无向链路总数 M 与随机种子信息；
    #   - 本次随机选中的 ONOS 接入交换机 Sc。
    # TODO(丙) 步骤 2：拼接【输出一：发包总数与编号】区块
    #   - 打印总共发送的 Packet-Out 探测包总数 plan.total_packets；
    #   - 按 packet_id 依次列出 Packet 1 ~ Packet K 及其类型说明（标定包/树边包/环路包）。
    # TODO(丙) 步骤 3：拼接【输出二：每条探测路径与实测 RTT】区块
    #   - 按 packet_id 升序对齐 plan.packets 与 measurements；
    #   - 每行格式示例：Packet 1: ONOS -> S3 -> ONOS    RTT1 = 2.410 ms。
    # TODO(丙) 步骤 4：拼接【输出三：全网单条链路时延解算结果】区块
    #   - 先打印控制信道估算值 ctrl_delay(ONOS, Sc)、矩阵秩 rank/num_unknowns 与最大残差；
    #   - 再按 (switch_sort_key(u), switch_sort_key(v)) 顺序逐行打印：
    #     link_delay(S1, S2) = 5.123 ms；
    #   - 若传入 ground_truth，在同行追加真值与绝对误差 |解算值 - 真值|，方便现场证明算法正确性。
    # TODO(丙) 步骤 5：用 "\n".join(lines) 返回完整字符串。
    raise NotImplementedError("TODO(丙): 实现 format_probing_report")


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
    # TODO(丙) 步骤 1：导入甲的 export_to_brain_graph 与已有应用平面的 brain.path.dijkstra
    #   - 注意兼容包运行方式，避免直接硬编码本机路径。
    # TODO(丙) 步骤 2：分别构造两张兼容 brain 的带权有向图：
    #   - hop_graph = export_to_brain_graph(topology, None)          （边权重恒为 1.0）
    #   - delay_graph = export_to_brain_graph(topology, estimated_delays_ms)（边权重为解算时延）
    # TODO(丙) 步骤 3：分别调用 dijkstra(hop_graph, src_switch, dst_switch)
    #   与 dijkstra(delay_graph, src_switch, dst_switch)；若任一返回 None 则抛出 ValueError。
    # TODO(丙) 步骤 4：按 estimated_delays_ms 计算 hop_route 的真实总时延 hop_route_delay_ms，
    #   与 delay_route 的总时延 delay_route_delay_ms（可直接取 delay_res["cost"]）。
    # TODO(丙) 步骤 5：按文档约定的 6 个键名返回结果字典。
    raise NotImplementedError("TODO(丙): 实现 compare_hop_vs_delay_routing")
