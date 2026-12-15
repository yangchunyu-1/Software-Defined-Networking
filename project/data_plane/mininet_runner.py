"""负责人：甲（数据平面）—— Mininet + OVS 真实拓扑启动器。

运行方式（WSL / Linux，需要 root 权限）：
    sudo python3 -m project.data_plane --switches 15 --baseline-out /tmp/mininet_baseline.json
"""

from __future__ import annotations

import argparse

from .topology_spec import RandomTopologySpec


def run_mininet_topology(
    spec: RandomTopologySpec,
    controller_ip: str = "127.0.0.1",
    controller_port: int = 6653,
    baseline_out: str | None = None,
    hold_cli: bool = True,
) -> None:
    """按 RandomTopologySpec 在真实 Mininet 中创建 15 台 OVS OpenFlow 1.3 交换机并连接 ONOS。"""
    # TODO(甲) 步骤 1：延迟导入 Mininet（避免在 Windows 侧 import 本模块报错）：
    #   from mininet.net import Mininet
    #   from mininet.node import RemoteController, OVSSwitch
    #   from mininet.link import TCLink
    #   from mininet.cli import CLI
    # TODO(甲) 步骤 2：创建 Mininet 并添加 RemoteController(ip=controller_ip, port=controller_port)，
    #   逐台创建 OpenFlow 1.3 交换机（dpid = switch_to_dpid(s).replace("of:", "")）。
    # TODO(甲) 步骤 3：遍历 spec.edges，使用 TCLink(delay=f"{spec.link_delays_ms[edge]}ms") 添加真实链路。
    # TODO(甲) 步骤 4：若 baseline_out 非空，调用 save_topology_baseline(spec, baseline_out)。
    # TODO(甲) 步骤 5：net.build(); net.start()，等待所有交换机连上 ONOS（可打印连接提示）；
    #   hold_cli 为 True 时进入 CLI(net)，否则等待 KeyboardInterrupt；finally 中调用 net.stop()。
    raise NotImplementedError("TODO(甲): 实现 run_mininet_topology")


def build_arg_parser() -> argparse.ArgumentParser:
    """构造数据平面启动命令行参数。"""
    # TODO(甲) 注册：
    #   --switches     (int, 默认 15)
    #   --extra-prob   (float, 默认 0.15)
    #   --seed         (int, 默认 None，不传则每次运行随机)
    #   --ctrl-ip      (str, 默认 "127.0.0.1")
    #   --ctrl-port    (int, 默认 6653)
    #   --baseline-out (str, 默认 "/tmp/mininet_baseline.json")
    raise NotImplementedError("TODO(甲): 实现 build_arg_parser")


def main(argv: list[str] | None = None) -> int:
    """解析参数 -> 生成随机拓扑 -> 拉起 Mininet。"""
    # TODO(甲) 调用 build_arg_parser().parse_args(argv) -> generate_random_topology -> run_mininet_topology，返回 0。
    raise NotImplementedError("TODO(甲): 实现 mininet_runner.main")
