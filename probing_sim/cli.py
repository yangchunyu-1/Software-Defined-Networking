"""负责人：丙（控制平面插件与展示层）—— 命令行入口（真实 Mininet+ONOS 模式与离线自测模式）。

演示运行方式：
    # 模式 1（主线 · 终端 A）：拉起 15 台交换机随机 Mininet 拓扑并注入真实 TCLink 时延
    sudo python3 -m probing_sim --start-mininet --verify-file /tmp/mn_truth.json

    # 模式 2（主线 · 终端 B）：从 ONOS 插件北向接口拉取实测报告并输出三段式答辩结果
    python3 -m probing_sim --onos-url http://127.0.0.1:8181 --trigger --verify-file /tmp/mn_truth.json --route-demo

    # 模式 3（离线回归）：无 Mininet/ONOS 时用纯 Python 跑通算法自测
    python3 -m probing_sim --offline-sim --verify --route-demo
"""

from __future__ import annotations

import argparse


def build_arg_parser() -> argparse.ArgumentParser:
    """构造命令行参数解析器。"""
    # TODO(丙) 步骤 1：创建 argparse.ArgumentParser(description="...")。
    # TODO(丙) 步骤 2：注册以下参数：
    #   真实 Mininet + ONOS 主线参数：
    #   - --start-mininet (action="store_true"): 启动 15 交换机随机 Mininet TCLink 拓扑
    #   - --ctrl-ip       (str, 默认 "127.0.0.1"): OpenFlow 控制器 IP
    #   - --ctrl-port     (int, 默认 6653):      OpenFlow 南向端口
    #   - --onos-url      (str, 默认 "http://127.0.0.1:8181"): ONOS REST 基地址
    #   - --user          (str, 默认 "karaf"):   ONOS REST 用户名
    #   - --password      (str, 默认 "karaf"):   ONOS REST 密码
    #   - --trigger       (action="store_true"): 先 POST /onos/delay/probe 触发新一轮真实探测
    #   - --verify-file   (str, 默认 None):      Mininet TCLink 真值 JSON 路径（用于输出误差核对）
    #   通用与离线自测参数：
    #   - --offline-sim   (action="store_true"): 离线纯 Python 仿真自测模式（不连 Mininet/ONOS）
    #   - --switches      (int, 默认 15):        交换机数量
    #   - --seed          (int, 默认 None):      随机种子；不传则每次运行生成全新拓扑
    #   - --extra-prob    (float, 默认 0.15):    随机补边概率
    #   - --jitter        (float, 默认 0.0):     离线模式 RTT 高斯噪声标准差（ms）
    #   - --verify        (action="store_true"): 离线模式打印与真值的误差校验列
    #   - --route-demo    (action="store_true"): 额外演示与 brain/path.py 的跳数 vs 时延选路对比
    # TODO(丙) 步骤 3：返回 parser。
    raise NotImplementedError("TODO(丙): 实现 build_arg_parser")


def run_demo(argv: list[str] | None = None) -> int:
    """按模式调度：拉起 Mininet 拓扑 / 拉取 ONOS 插件实测报告 / 离线算法自测。"""
    # TODO(丙) 步骤 1：解析命令行参数 args = build_arg_parser().parse_args(argv)。
    # TODO(丙) 步骤 2：分支 A —— args.start_mininet 为 True：
    #   - 调用甲的 generate_random_network(num_switches=args.switches, extra_edge_prob=args.extra_prob, seed=args.seed)
    #   - 调用甲的 run_mininet_topology(network, controller_ip=args.ctrl_ip, controller_port=args.ctrl_port,
    #                                    ground_truth_out=args.verify_file, hold_cli=True)。
    # TODO(丙) 步骤 3：分支 B —— args.offline_sim 为 True（无环境离线算法回归）：
    #   - generate_random_network -> plan_probing_paths(net.topology) -> simulate_probe_rtts
    #     -> solve_link_delays -> format_probing_report（--verify 时传入 ground_truth）。
    # TODO(丙) 步骤 4：分支 C（默认主线 · 真实 ONOS 北向读取）：
    #   - 调用甲的 fetch_onos_delay_report(onos_url=args.onos_url, auth=(args.user, args.password),
    #                                       trigger_probe=args.trigger) 拿到 (topology, plan, measurements, result)；
    #   - 若 args.verify_file 非空，从 JSON 读取 TCLink 真值构造 GroundTruthNetwork 用于误差比对；
    #   - 调用 format_probing_report(...) 并 print()。
    # TODO(丙) 步骤 5：当 args.route_demo 为 True 时，选择一对端到端交换机
    #   （例如 topology.switches[0] 与 topology.switches[-1]），
    #   调用 compare_hop_vs_delay_routing(...) 并打印「跳数 vs 时延」对比结果。
    # TODO(丙) 步骤 6：返回退出码 0。
    raise NotImplementedError("TODO(丙): 实现 run_demo")
