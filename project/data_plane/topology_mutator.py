"""负责人：甲（数据平面）—— 主动改变拓扑：物理断链 / 恢复 / 随机扰动一条环路边。

用途：测试应用平面 `main.py` 的断链感知链路（poll_loop -> topo.diff -> flow.affected ->
flow.recompute）。断掉一条**非桥边（环路边）**后网络仍连通，重算能换到替代路径；
断掉桥边会导致 unreachable，测不到「换路成功」的效果，故本模块默认只断环路边。

职责边界：
- 本模块不导入 application_plane / control_plane 内部代码；
- 纯逻辑部分（选边、桥边判断、扰动规划）不依赖 Mininet，Windows 侧可用标准库测试；
- 真正操作 Mininet 的函数延迟导入 mininet，仅在 WSL / Linux 真机环境调用。
"""

from __future__ import annotations

import random
from typing import TYPE_CHECKING

from .topology_spec import RandomTopologySpec, normalize_edge

if TYPE_CHECKING:  # 仅类型检查用，运行时绝不 import mininet
    from mininet.net import Mininet


def find_bridge_edges(spec: RandomTopologySpec) -> set[tuple[str, str]]:
    """返回拓扑中所有桥边（割边）。

    桥边 = 去掉它之后图会断开的边。断桥边会让网络不连通，扰动时应避开。
    用 Tarjan 算法在线性时间内求出全部桥边（低值法）。
    """
    adj: dict[str, list[str]] = {s: [] for s in spec.switches}
    for u, v in spec.edges:
        adj[u].append(v)
        adj[v].append(u)

    tin: dict[str, int] = {}
    low: dict[str, int] = {}
    bridges: set[tuple[str, str]] = set()
    timer = 0

    def dfs(node: str, parent: str | None) -> None:
        nonlocal timer
        tin[node] = low[node] = timer
        timer += 1
        for nxt in adj[node]:
            if nxt == parent:
                continue
            if nxt in tin:
                low[node] = min(low[node], tin[nxt])
            else:
                dfs(nxt, node)
                low[node] = min(low[node], low[nxt])
                if low[nxt] > tin[node]:
                    bridges.add(normalize_edge(node, nxt))

    for s in spec.switches:
        if s not in tin:
            dfs(s, None)
    return bridges


def pick_mutable_edge(
    spec: RandomTopologySpec,
    rng: random.Random | None = None,
) -> tuple[str, str] | None:
    """随机挑一条可用于断链测试的边：非桥边（断掉后网络仍连通）。

    没有环路边（图本身是一棵树）时返回 None，表示无安全可断的边。
    """
    rng = rng or random.Random()
    bridges = find_bridge_edges(spec)
    candidates = [e for e in spec.edges if e not in bridges]
    if not candidates:
        return None
    return rng.choice(candidates)


def plan_disturbance_sequence(
    spec: RandomTopologySpec,
    rounds: int = 3,
    down_seconds: float = 8.0,
    up_seconds: float = 5.0,
    seed: int | None = None,
) -> list[dict]:
    """生成一串「断某条环路边 -> 停 down_seconds -> 恢复 -> 停 up_seconds」的扰动计划。

    每轮随机挑一条（可能重复）非桥边。返回的每条计划项可直接交给
    run_disturbance_once 或 mininet_runner 的扰动循环执行。
    """
    rng = random.Random(seed)
    plan: list[dict] = []
    for _ in range(rounds):
        edge = pick_mutable_edge(spec, rng)
        if edge is None:
            continue
        plan.append(
            {
                "edge": edge,
                "down_seconds": down_seconds,
                "up_seconds": up_seconds,
            }
        )
    return plan


def _require_mininet():
    """延迟导入 Mininet，避免在无 Mininet 环境 import 本模块即报错。"""
    try:
        from mininet.net import Mininet  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "Mininet 未安装，无法操作运行中的拓扑；请改用纯逻辑函数或安装 mininet"
        ) from exc


def set_link_status(
    net: "Mininet",
    src: str,
    dst: str,
    status: str,
) -> bool:
    """物理断开 / 恢复 net 中 src 与 dst 交换机之间的链路。

    status: "down" 断开，非 "down"（如 "up"）恢复。
    底层调用 Mininet 的 configLinkStatus，ONOS 会通过 LLDP 感知到链路状态变化。
    """
    _require_mininet()
    if status == "down":
        net.configLinkStatus(src, dst, "down")
    else:
        net.configLinkStatus(src, dst, "up")
    return True


def run_disturbance_once(
    net: "Mininet",
    edge: tuple[str, str],
    down_seconds: float = 8.0,
    up_seconds: float = 5.0,
) -> None:
    """对运行中的 Mininet 执行一次「断链 -> 等待 -> 恢复 -> 等待」。

    down_seconds 要大于应用平面 poll_loop 的轮询间隔（默认 5s），
    确保断链后的至少一轮 diff 能捕获 edges_removed 并触发 recompute。
    """
    import time

    u, v = edge
    set_link_status(net, u, v, "down")
    print(f"[data_plane] 链路 {u}-{v} 已断开（{down_seconds}s 后恢复）")
    time.sleep(down_seconds)
    set_link_status(net, u, v, "up")
    print(f"[data_plane] 链路 {u}-{v} 已恢复")
    time.sleep(up_seconds)


def break_link(
    net: "Mininet",
    edge: tuple[str, str],
) -> None:
    """断掉 net 中 edge 这条链路，且**不自动恢复**（保持 down 直到外部干预）。

    用于手动观察应用平面断链感知与路径重算，链路会一直保持断开，
    拓扑存活期间由调用方控制何时退出（Ctrl+C）或调用 set_link_status 恢复。
    """
    u, v = edge
    set_link_status(net, u, v, "down")
    print(f"[data_plane] 链路 {u}-{v} 已断开（保持 down，不自动恢复；Ctrl+C 退出）")
