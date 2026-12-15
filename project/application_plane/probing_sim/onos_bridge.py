"""负责人：丙 —— 真机桥接层（连接真实 ONOS 控制平面插件与 Python probing_sim / brain）。

设计目的：
1. 严格遵循「只增不改」原则：不修改 models.py 与任何已冻结的 13 个函数签名；
2. 将真实 Mininet + ONOS 环境下的控制平面主动发包插件（/onos/gwarp/probe/*）采集到的
   在线拓扑、探测包序列、纳秒级实测 RTT 以及真实 OVS 物理端口号，无缝转换为冻结的数据结构
   （TopologyGraph、ProbePlan、RTTMeasurement、DelaySolveResult）；
3. 当乙完成 solver.py 后，自动优先调用乙的 Python solve_link_delays() 对真机实测 RTT 解算；
   当甲/乙尚未填完 TODO 时，自动回退使用 ONOS 插件内置的同构最小二乘解算结果与真实端口图，
   保证无论开发进度如何，真机端到端测量与 brain/path.py 选路闭环随时可运行。
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any
import urllib.error
import urllib.request

from . import output as _output
from . import solver as _solver
from .models import (
    DelaySolveResult,
    EdgeKey,
    GroundTruthNetwork,
    ProbePacketSpec,
    ProbePlan,
    RTTMeasurement,
    TopologyGraph,
    normalize_edge,
    switch_sort_key,
)

DEFAULT_ONOS_URL = "http://127.0.0.1:8181"
DEFAULT_ONOS_USER = "onos"
DEFAULT_ONOS_PASS = "rocks"


@dataclass(frozen=True)
class RealOnosProbeBundle:
    """封装从真实 ONOS 插件采集并转换后的全套冻结模型对象与真实物理端口图。"""

    topology: TopologyGraph
    plan: ProbePlan
    measurements: list[RTTMeasurement]
    result: DelaySolveResult
    real_port_graph: dict[str, dict[str, dict[str, Any]]]
    device_to_alias: dict[str, str]
    controller_switch_device: str
    duration_ms: int
    rounds: int


def _parse_alias_edge(edge_key_str: str) -> EdgeKey:
    parts = edge_key_str.split("-", 1)
    if len(parts) != 2:
        raise ValueError(f"Invalid alias edge key from ONOS plugin: {edge_key_str!r}")
    return normalize_edge(parts[0], parts[1])


def _request_onos_json(
    method: str,
    url: str,
    user: str = DEFAULT_ONOS_USER,
    password: str = DEFAULT_ONOS_PASS,
    body: dict[str, Any] | None = None,
    timeout_sec: float = 60.0,
) -> dict[str, Any]:
    """直连 ONOS 北向 REST 接口（强制绕过系统 HTTP 代理，防止 127.0.0.1 被代理劫持报 502）。"""
    token = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
    headers = {
        "Authorization": f"Basic {token}",
        "Accept": "application/json",
    }
    raw_data = None
    if body is not None:
        raw_data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=raw_data, headers=headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout_sec) as resp:
            text = resp.read().decode("utf-8")
            return json.loads(text) if text.strip() else {}
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        raise RuntimeError(
            f"ONOS 插件接口返回 HTTP {exc.code} ({url}): {err_body}"
        ) from exc
    except (urllib.error.URLError, OSError) as exc:
        raise RuntimeError(
            f"无法连接真实 ONOS 控制器 ({url})，请确认 Docker ONOS 已启动且 com.synx.gwarp 插件已部署: {exc}"
        ) from exc


def parse_plugin_payload(payload: dict[str, Any]) -> RealOnosProbeBundle:
    """将 ONOS 插件 /onos/gwarp/probe/run 响应 JSON 解析为 probing_sim 冻结模型。"""
    if not isinstance(payload, dict) or not payload.get("ok"):
        raise RuntimeError(f"ONOS 插件探测未成功: {payload!r}")

    device_to_alias: dict[str, str] = {
        str(dev): str(alias)
        for dev, alias in (payload.get("deviceToAlias") or {}).items()
    }
    if not device_to_alias:
        raise ValueError("ONOS 插件返回的 deviceToAlias 为空（当前可能无在线交换机）")

    switches = sorted(device_to_alias.values(), key=switch_sort_key)
    raw_brain_graph = payload.get("brainGraph") or {}

    # 提取归一化无向边、邻接表与保留真实 OVS 物理端口号的有向图
    edge_set: set[EdgeKey] = set()
    adjacency_sets: dict[str, set[str]] = {sw: set() for sw in switches}
    real_port_graph: dict[str, dict[str, dict[str, Any]]] = {sw: {} for sw in switches}

    for u_dev, nbrs in raw_brain_graph.items():
        u_alias = device_to_alias.get(u_dev, str(u_dev))
        real_port_graph.setdefault(u_alias, {})
        adjacency_sets.setdefault(u_alias, set())
        for v_dev, edge_info in (nbrs or {}).items():
            v_alias = device_to_alias.get(v_dev, str(v_dev))
            if u_alias == v_alias:
                continue
            edge_set.add(normalize_edge(u_alias, v_alias))
            adjacency_sets[u_alias].add(v_alias)
            adjacency_sets.setdefault(v_alias, set()).add(u_alias)
            real_port_graph[u_alias][v_alias] = {
                "sport": int(edge_info["sport"]),
                "dport": int(edge_info["dport"]),
                "weight": float(edge_info["weight"]),
                "src_device": str(u_dev),
                "dst_device": str(v_dev),
            }

    ordered_edges = sorted(
        edge_set,
        key=lambda e: (switch_sort_key(e[0]), switch_sort_key(e[1])),
    )
    adjacency = {
        sw: sorted(adjacency_sets.get(sw, set()), key=switch_sort_key)
        for sw in switches
    }

    sc_alias = str(payload["controllerSwitchAlias"])
    sc_device = str(payload["controllerSwitch"])
    seed_val = payload.get("seed")
    seed = int(seed_val) if seed_val is not None else None

    topology = TopologyGraph(
        switches=switches,
        edges=ordered_edges,
        adjacency=adjacency,
        controller_switch=sc_alias,
        seed=seed,
    )

    # 解析探测方案与真机实测 RTT
    packets: list[ProbePacketSpec] = []
    measurements: list[RTTMeasurement] = []
    spanning_tree_parent: dict[str, str | None] = {sc_alias: None}

    for item in payload.get("measurements") or []:
        pkt_id = int(item["packetId"])
        category = str(item["category"])
        raw_target = item.get("targetEdge")
        target_edge = _parse_alias_edge(str(raw_target)) if raw_target else None
        path = [str(node) for node in item["path"]]
        rtt_ms = float(item["rttMs"])

        packets.append(
            ProbePacketSpec(
                packet_id=pkt_id,
                category=category,
                target_edge=target_edge,
                path=path,
            )
        )
        measurements.append(
            RTTMeasurement(
                packet_id=pkt_id,
                path=path,
                rtt_ms=rtt_ms,
            )
        )

        # 从 BFS 树边往返路径 [ONOS, Sc, ..., parent, target, parent, ..., Sc, ONOS] 还原生成树父指针
        if category == "tree_branch" and len(path) >= 5:
            mid = len(path) // 2
            target_sw = path[mid]
            parent_sw = path[mid - 1]
            spanning_tree_parent[target_sw] = parent_sw

    packets.sort(key=lambda p: p.packet_id)
    measurements.sort(key=lambda m: m.packet_id)
    covered_edges = sorted(
        {p.target_edge for p in packets if p.target_edge is not None},
        key=lambda e: (switch_sort_key(e[0]), switch_sort_key(e[1])),
    )

    plan = ProbePlan(
        controller_switch=sc_alias,
        total_packets=len(packets),
        packets=packets,
        spanning_tree_parent=spanning_tree_parent,
        covered_edges=covered_edges,
    )

    # 优先交给乙的 Python solver.solve_link_delays 解算真机 RTT；若乙尚未实现则回退使用插件同构解算值
    try:
        result = _solver.solve_link_delays(topology, plan, measurements)
    except NotImplementedError:
        est_links: dict[EdgeKey, float] = {
            _parse_alias_edge(k): float(v)
            for k, v in (payload.get("estimatedLinkDelaysMs") or {}).items()
        }
        result = DelaySolveResult(
            estimated_link_delays_ms=est_links,
            estimated_ctrl_delay_ms=float(payload["estimatedCtrlDelayMs"]),
            matrix_rank=int(payload["matrixRank"]),
            num_unknowns=int(payload["numUnknowns"]),
            max_residual_ms=float(payload["maxResidualMs"]),
        )

    return RealOnosProbeBundle(
        topology=topology,
        plan=plan,
        measurements=measurements,
        result=result,
        real_port_graph=real_port_graph,
        device_to_alias=device_to_alias,
        controller_switch_device=sc_device,
        duration_ms=int(payload.get("durationMs", 0)),
        rounds=int(payload.get("rounds", 1)),
    )


def run_real_onos_probing(
    onos_url: str = DEFAULT_ONOS_URL,
    onos_user: str = DEFAULT_ONOS_USER,
    onos_pass: str = DEFAULT_ONOS_PASS,
    controller_switch: str | None = None,
    seed: int | None = None,
    rounds: int = 5,
    timeout_ms: int = 1000,
) -> RealOnosProbeBundle:
    """触发真实 ONOS 控制平面插件执行一次 Packet-Out 主动探测并返回冻结模型数据包。"""
    base = onos_url.rstrip("/")
    endpoint = f"{base}/onos/gwarp/probe/run"

    req_body: dict[str, Any] = {
        "rounds": int(rounds),
        "timeoutMs": int(timeout_ms),
    }
    if controller_switch:
        req_body["controllerSwitch"] = controller_switch
    if seed is not None:
        req_body["seed"] = int(seed)

    payload = _request_onos_json(
        "POST",
        endpoint,
        user=onos_user,
        password=onos_pass,
        body=req_body,
        timeout_sec=max(30.0, rounds * 4.0),
    )
    return parse_plugin_payload(payload)


def load_mininet_ground_truth(
    truth_json_path: str | Path,
    topology: TopologyGraph,
    fallback_ctrl_delay_ms: float,
) -> GroundTruthNetwork:
    """从 Mininet TCLink 真值文件加载物理设定时延，供 --real-onos --verify 并列打印真机误差。

    兼容两种 JSON 结构：
    1. 直接映射：{"S1-S3": 17.0, "S1-S5": 8.0, ...}
    2. topo_probe.py 汇总文件：{"trueDelaysMs": {"S1-S3": 17.0, ...}, ...}
    """
    raw = json.loads(Path(truth_json_path).read_text(encoding="utf-8"))
    if isinstance(raw, dict) and isinstance(raw.get("trueDelaysMs"), dict):
        delay_dict = raw["trueDelaysMs"]
    elif isinstance(raw, dict):
        delay_dict = raw
    else:
        raise ValueError(f"Unsupported truth JSON format in {truth_json_path}")

    true_links: dict[EdgeKey, float] = {}
    for key_str, val in delay_dict.items():
        if key_str == "ctrl_delay_ms":
            continue
        true_links[_parse_alias_edge(str(key_str))] = float(val)

    missing = [e for e in topology.edges if e not in true_links]
    if missing:
        raise ValueError(f"Truth JSON 缺少当前真机拓扑中的链路真值: {missing}")

    true_ctrl = float(raw.get("ctrl_delay_ms", fallback_ctrl_delay_ms))
    return GroundTruthNetwork(
        topology=topology,
        true_link_delays_ms=true_links,
        true_ctrl_delay_ms=true_ctrl,
    )


def compare_real_routing(
    bundle: RealOnosProbeBundle,
    src_switch: str,
    dst_switch: str,
) -> dict[str, Any]:
    """基于真机解算时延与真实物理端口图执行应用平面 brain/path.py 选路对比。

    若甲已完成 export_to_brain_graph，优先走 output.compare_hop_vs_delay_routing；
    若甲尚未完成，则直接使用插件返回的真实 OVS 物理端口图驱动 brain/path.py 的 dijkstra()。
    """
    try:
        return _output.compare_hop_vs_delay_routing(
            bundle.topology,
            bundle.result.estimated_link_delays_ms,
            src_switch,
            dst_switch,
        )
    except NotImplementedError:
        dijkstra = _output._load_brain_dijkstra()
        norm_delays = {
            normalize_edge(u, v): float(d)
            for (u, v), d in bundle.result.estimated_link_delays_ms.items()
        }

        hop_graph: dict[str, dict[str, dict[str, Any]]] = {}
        delay_graph: dict[str, dict[str, dict[str, Any]]] = {}
        for u, nbrs in bundle.real_port_graph.items():
            hop_graph[u] = {}
            delay_graph[u] = {}
            for v, info in nbrs.items():
                edge_delay = norm_delays[normalize_edge(u, v)]
                hop_graph[u][v] = {
                    "sport": info["sport"],
                    "dport": info["dport"],
                    "weight": 1.0,
                }
                delay_graph[u][v] = {
                    "sport": info["sport"],
                    "dport": info["dport"],
                    "weight": max(0.01, edge_delay),
                }

        hop_res = dijkstra(hop_graph, src_switch, dst_switch)
        delay_res = dijkstra(delay_graph, src_switch, dst_switch)
        if hop_res is None or delay_res is None:
            raise ValueError(f"No reachable route between {src_switch} and {dst_switch}")

        hop_route = list(hop_res["path"])
        delay_route = list(delay_res["path"])
        hop_delay_ms = sum(
            norm_delays[normalize_edge(hop_route[i], hop_route[i + 1])]
            for i in range(len(hop_route) - 1)
        )
        delay_delay_ms = sum(
            norm_delays[normalize_edge(delay_route[i], delay_route[i + 1])]
            for i in range(len(delay_route) - 1)
        )
        return {
            "src": src_switch,
            "dst": dst_switch,
            "hop_route": hop_route,
            "hop_route_delay_ms": float(hop_delay_ms),
            "delay_route": delay_route,
            "delay_route_delay_ms": float(delay_delay_ms),
        }
