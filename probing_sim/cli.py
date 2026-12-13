"""负责人：丙（控制平面插件与展示层）—— 命令行入口与全流程串联。

演示运行方式：
    python3 -m probing_sim
    python3 -m probing_sim --verify --route-demo
    python3 -m probing_sim --seed 42 --jitter 0.05 --verify
"""

from __future__ import annotations

import argparse


def build_arg_parser() -> argparse.ArgumentParser:
    """构造命令行参数解析器。"""
    # TODO(丙) 步骤 1：创建 argparse.ArgumentParser(description="...")。
    # TODO(丙) 步骤 2：注册以下参数：
    #   - --switches   (int, 默认 15):        交换机数量
    #   - --seed       (int, 默认 None):      随机种子；不传则每次运行生成全新拓扑
    #   - --extra-prob (float, 默认 0.15):    随机补边概率
    #   - --jitter     (float, 默认 0.0):     RTT 测量高斯噪声标准差（ms）
    #   - --verify     (action="store_true"): 打印与底层真值的绝对误差校验列
    #   - --route-demo (action="store_true"): 额外演示与 brain/path.py 的跳数 vs 时延选路对比
    # TODO(丙) 步骤 3：返回 parser。
    raise NotImplementedError("TODO(丙): 实现 build_arg_parser")


def run_demo(argv: list[str] | None = None) -> int:
    """串联四步完整流程：甲建网 -> 乙规划 -> 甲测 RTT -> 乙解算 -> 丙输出。"""
    # TODO(丙) 步骤 1：解析命令行参数 args = build_arg_parser().parse_args(argv)。
    # TODO(丙) 步骤 2：调用甲的 generate_random_network(...) 生成底层网络 ground_truth。
    # TODO(丙) 步骤 3：调用乙的 plan_probing_paths(ground_truth.topology) 生成主动探测方案 plan
    #   - 注意：严禁把 ground_truth 传给乙的函数！
    # TODO(丙) 步骤 4：调用甲的 simulate_probe_rtts(ground_truth, plan, jitter_std_ms=args.jitter, seed=args.seed)
    #   生成 RTTMeasurement 列表 measurements。
    # TODO(丙) 步骤 5：调用乙的 solve_link_delays(ground_truth.topology, plan, measurements)
    #   反解出全网链路时延 result。
    # TODO(丙) 步骤 6：调用丙的 format_probing_report(...) 并 print()；
    #   - 仅当 args.verify 为 True 时传入 ground_truth=ground_truth。
    # TODO(丙) 步骤 7：当 args.route_demo 为 True 时，选择一对端到端交换机
    #   （例如 topology.switches[0] 与 topology.switches[-1]），
    #   调用 compare_hop_vs_delay_routing(...) 并打印对比结果。
    # TODO(丙) 步骤 8：返回退出码 0。
    raise NotImplementedError("TODO(丙): 实现 run_demo")
