"""负责人：丙（应用平面展示与答辩 CLI）—— 读取控制平面时延插件报告并对比选路。

职责边界（严格解耦）：
- 本文件不导入 project/data_plane 中的任何代码；
- 只通过北向 HTTP REST（/onos/delay/report、/onos/delay/probe、/onos/v1/links）与 ONOS 通信。

运行方式：
    cd project/application_plane
    python3 delay_cli.py --onos-url http://127.0.0.1:8181 --trigger --baseline /tmp/mininet_baseline.json --route-demo
"""

from __future__ import annotations

import argparse


def format_probing_report(report: dict, baseline: dict | None = None) -> str:
    """将 ONOS 插件北向返回的 JSON 报告格式化为老师要求的三类答辩必显信息。

    输出区块：
        1. 发包总数与编号（Packet 1、Packet 2……）
        2. 每条探测路径的完整交换机序列与实测 RTT（ONOS -> Sc -> ... -> Sc -> ONOS, RTTk = ... ms）
        3. 全网每一对相邻交换机之间的单条链路时延（link_delay(Si, Sj) = ... ms）
        可选：传入 baseline（Mininet TCLink 基线 JSON）时并列打印误差核对列。
    """
    # TODO(丙) 步骤 1：解析 report 中的 topology / plan / measurements / result 字段；
    # TODO(丙) 步骤 2：拼接【拓扑概览】、【发包总数与编号】、【路径与实测 RTT】、【全网链路时延结果】；
    # TODO(丙) 步骤 3：若 baseline 非空，对每条边追加基线时延与绝对误差 |实测 - 基线|；
    # TODO(丙) 步骤 4：返回拼接后的字符串。
    raise NotImplementedError("TODO(丙): 实现 format_probing_report")


def compare_hop_vs_delay_routing(
    graph: dict,
    link_delays_ms: dict[tuple[str, str], float],
    src_dpid: str,
    dst_dpid: str,
) -> dict:
    """使用 path.dijkstra() 对比「按跳数 (weight=1)」与「按实测时延 (加权)」的选路结果。

    返回字典固定键名：
        {
            "src": src_dpid,
            "dst": dst_dpid,
            "hop_route": list[str],
            "hop_route_delay_ms": float,
            "delay_route": list[str],
            "delay_route_delay_ms": float,
        }
    """
    # TODO(丙) 步骤 1：调用 path.dijkstra(graph, src_dpid, dst_dpid) 得到跳数最短路 hop_res；
    # TODO(丙) 步骤 2：调用 topo.apply_link_delays(graph, link_delays_ms) 得到带权图 weighted_graph，
    #   再调用 path.dijkstra(weighted_graph, src_dpid, dst_dpid) 得到时延最低路 delay_res；
    # TODO(丙) 步骤 3：累加 hop_res["path"] 在 link_delays_ms 上的总时延，并整理固定 6 键字典返回。
    raise NotImplementedError("TODO(丙): 实现 compare_hop_vs_delay_routing")


def build_arg_parser() -> argparse.ArgumentParser:
    """构造应用平面时延展示 CLI 参数解析器。"""
    # TODO(丙) 注册参数：
    #   --onos-url   (str, 默认 "http://127.0.0.1:8181")
    #   --user       (str, 默认 "karaf")
    #   --password   (str, 默认 "karaf")
    #   --trigger    (action="store_true"): 先 POST /onos/delay/probe 触发新一轮探测
    #   --sc         (str, 默认 None):      可选指定接入交换机名（如 "S3"）
    #   --baseline   (str, 默认 None):      可选 Mininet TCLink 基线 JSON 路径
    #   --route-demo (action="store_true"): 额外拉取 /onos/v1/links 演示跳数 vs 时延选路对比
    raise NotImplementedError("TODO(丙): 实现 build_arg_parser")


def main(argv: list[str] | None = None) -> int:
    """拉取北向报告 -> 打印答辩三段式输出 -> 可选跳数 vs 时延选路对比。"""
    # TODO(丙) 步骤 1：解析命令行参数 args = build_arg_parser().parse_args(argv)；
    # TODO(丙) 步骤 2：通过 urllib 或 aiohttp 调用 /onos/delay/probe（--trigger）或 /onos/delay/report；
    # TODO(丙) 步骤 3：如指定 --baseline 则读取 JSON；调用 format_probing_report 并 print；
    # TODO(丙) 步骤 4：如指定 --route-demo，拉取 /onos/v1/links + /onos/delay/links，
    #   调用 compare_hop_vs_delay_routing 并打印对比结果；返回 0。
    raise NotImplementedError("TODO(丙): 实现 delay_cli.main")


if __name__ == "__main__":
    raise SystemExit(main())
