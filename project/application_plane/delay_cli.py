"""负责人：丙（应用平面展示与答辩 CLI）—— 读取控制平面时延插件报告并对比选路。

职责边界（严格解耦）：
- 本文件不导入 project/data_plane 中的任何代码；
- 只通过北向 HTTP REST（/onos/gwarp/probe/run、/onos/gwarp/probe/delays、/onos/v1/links）与 ONOS 通信。

运行方式：
    cd project/application_plane
    python3 delay_cli.py --onos-url http://127.0.0.1:8181 --trigger --baseline /tmp/mininet_baseline.json --route-demo
"""

from __future__ import annotations

import __future__
import argparse
import base64
import json
from pathlib import Path
import sys
import types
from typing import Any
import urllib.error
import urllib.request

_APP_DIR = Path(__file__).resolve().parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

import topo as _topo  # noqa: E402

_CATEGORY_LABELS: dict[str, str] = {
    "control_calibration": "控制信道标定包",
    "tree_branch": "BFS 树边往返包",
    "fundamental_cycle": "非树边基本环路包",
}


def _switch_sort_key(switch_id: str) -> tuple[int, str]:
    text = str(switch_id).strip()
    if text and text[0] in ("S", "s") and text[1:].isdigit():
        return (int(text[1:]), text)
    if text.lower().startswith("of:") and len(text) > 3:
        try:
            return (int(text[3:], 16), text)
        except ValueError:
            pass
    return (10**9, text)


def _normalize_edge(u: str, v: str) -> tuple[str, str]:
    return (u, v) if _switch_sort_key(u) <= _switch_sort_key(v) else (v, u)


def _load_dijkstra():
    """加载同目录 path.py 的 dijkstra（兼容 Python 3.9 与 3.10+，不修改 path.py 源码）。"""
    try:
        import path as _path_mod
        return _path_mod.dijkstra
    except TypeError:
        path_py = _APP_DIR / "path.py"
        source = path_py.read_text(encoding="utf-8")
        code = compile(
            source,
            str(path_py),
            "exec",
            flags=__future__.annotations.compiler_flag,
            dont_inherit=True,
        )
        module = types.ModuleType("path")
        module.__file__ = str(path_py)
        exec(code, module.__dict__)
        sys.modules["path"] = module
        return module.dijkstra


def _http_json(
    method: str,
    url: str,
    user: str,
    password: str,
    body: dict[str, Any] | None = None,
    timeout_sec: float = 60.0,
) -> dict[str, Any]:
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
        err_text = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"ONOS REST 返回 HTTP {exc.code} ({url}): {err_text}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise RuntimeError(f"无法连接 ONOS ({url}): {exc}") from exc


def _extract_baseline_delays(baseline: dict | None) -> dict[tuple[str, str], float] | None:
    if not baseline:
        return None
    raw_map = None
    if isinstance(baseline.get("trueDelaysMs"), dict):
        raw_map = baseline["trueDelaysMs"]
    elif isinstance(baseline.get("link_delays_ms"), dict):
        raw_map = baseline["link_delays_ms"]
    elif isinstance(baseline, dict):
        raw_map = baseline

    parsed: dict[tuple[str, str], float] = {}
    for key_str, val in (raw_map or {}).items():
        if "-" not in str(key_str):
            continue
        u, v = str(key_str).split("-", 1)
        parsed[_normalize_edge(u.strip(), v.strip())] = float(val)
    return parsed or None


def format_probing_report(report: dict, baseline: dict | None = None) -> str:
    """将 ONOS 插件北向返回的 JSON 报告格式化为老师要求的三类答辩必显信息。

    输出区块：
        1. 发包总数与编号（Packet 1、Packet 2……）
        2. 每条探测路径的完整交换机序列与实测 RTT（ONOS -> Sc -> ... -> Sc -> ONOS, RTTk = ... ms）
        3. 全网每一对相邻交换机之间的单条链路时延（link_delay(Si, Sj) = ... ms）
        可选：传入 baseline（Mininet TCLink 基线 JSON）时并列打印误差核对列。
    """
    # 兼容 com.synx.gwarp 平坦 JSON 结构与嵌套 {topology, plan, measurements, result} 结构
    if "topology" in report and "result" in report:
        topo_obj = report["topology"]
        plan_obj = report.get("plan") or {}
        res_obj = report["result"]
        switches = sorted(topo_obj.get("switches") or [], key=_switch_sort_key)
        sc_alias = str(topo_obj.get("controllerSwitch") or topo_obj.get("controller_switch") or "?")
        sc_device = str((topo_obj.get("dpidMap") or {}).get(sc_alias, sc_alias))
        seed_val = topo_obj.get("seed")
        rounds = int(report.get("rounds", 1))
        measurements = list(report.get("measurements") or [])
        plan_packets = {int(p["packetId"]): p for p in (plan_obj.get("packets") or [])}
        est_raw = res_obj.get("estimatedLinkDelaysMs") or res_obj.get("estimated_link_delays_ms") or {}
        est_ctrl = float(res_obj.get("estimatedCtrlDelayMs", res_obj.get("estimated_ctrl_delay_ms", 0.0)))
        solved_links = int(res_obj.get("solvedLinks", len(est_raw)))
        total_links = int(report.get("numLinks", len(est_raw)))
    else:
        dev_to_alias = report.get("deviceToAlias") or {}
        switches = sorted(
            dev_to_alias.values() if dev_to_alias else (report.get("switches") or []),
            key=_switch_sort_key,
        )
        sc_alias = str(report.get("controllerSwitchAlias") or report.get("controllerSwitch") or "?")
        sc_device = str(report.get("controllerSwitch") or sc_alias)
        seed_val = report.get("seed")
        rounds = int(report.get("rounds", 1))
        measurements = list(report.get("measurements") or [])
        plan_packets = {}
        est_raw = report.get("estimatedLinkDelaysMs") or {}
        est_ctrl = float(report.get("estimatedCtrlDelayMs", 0.0))
        solved_links = int(report.get("solvedLinks", len(est_raw)))
        total_links = int(report.get("numLinks", len(est_raw)))

    est_delays: dict[tuple[str, str], float] = {}
    for k, v in est_raw.items():
        if isinstance(k, (tuple, list)) and len(k) == 2:
            edge = _normalize_edge(str(k[0]), str(k[1]))
        else:
            u, v_part = str(k).split("-", 1)
            edge = _normalize_edge(u.strip(), v_part.strip())
        est_delays[edge] = float(v)

    ordered_edges = sorted(
        est_delays.keys(),
        key=lambda e: (_switch_sort_key(e[0]), _switch_sort_key(e[1])),
    )
    measurements.sort(key=lambda m: int(m.get("packetId", m.get("packet_id", 0))))
    baseline_delays = _extract_baseline_delays(baseline)

    sep_major = "=" * 78
    sep_minor = "-" * 78
    switch_span = f"{len(switches)} 台 ({switches[0]} ~ {switches[-1]})" if switches else "0 台"
    seed_desc = "None (动态随机选择 Sc)" if seed_val is None else str(seed_val)

    calib_cnt = tree_cnt = cycle_cnt = 0
    packet_rows: list[tuple[int, str, str | None, list[str], float]] = []
    for item in measurements:
        pid = int(item.get("packetId", item.get("packet_id", 0)))
        pkt_meta = plan_packets.get(pid, {})
        category = str(item.get("category") or pkt_meta.get("category") or "")
        target = item.get("targetEdge") if "targetEdge" in item else pkt_meta.get("targetEdge")
        path_nodes = [str(x) for x in (item.get("path") or pkt_meta.get("path") or [])]
        rtt_ms = float(item.get("rttMs", item.get("rtt_ms", 0.0)))
        if category == "control_calibration":
            calib_cnt += 1
        elif category == "tree_branch":
            tree_cnt += 1
        elif category == "fundamental_cycle":
            cycle_cnt += 1
        packet_rows.append((pid, category, str(target) if target else None, path_nodes, rtt_ms))

    lines: list[str] = [
        sep_major,
        "SDN 应用平面答辩展示报告 (delay_cli -> ONOS 主动发包实测)",
        sep_major,
        "【拓扑概览】",
        f"  在线交换机规模    : {switch_span}",
        f"  无向物理链路总数  : M = {len(ordered_edges)} 条",
        f"  ONOS 单点探测接入 : Sc = {sc_alias} ({sc_device})",
        f"  采样轮数 / 种子   : rounds = {rounds} | seed = {seed_desc}",
        "",
        sep_minor,
        "【输出一：发包总数与编号】",
        f"  主动探测发包总数  : K = {len(packet_rows)} 个 "
        f"(标定包 {calib_cnt} + 树边包 {tree_cnt} + 环路包 {cycle_cnt})",
    ]

    for pid, category, target, _, _ in packet_rows:
        label = _CATEGORY_LABELS.get(category, category or "探测包")
        target_desc = f"ONOS <-> {sc_alias}" if not target else f"({target.replace('-', ', ')})"
        lines.append(f"  Packet {pid}: [{label}] 目标 = {target_desc}")

    lines.extend(["", sep_minor, "【输出二：每条探测路径与实测 RTT】"])
    for pid, _, _, path_nodes, rtt_ms in packet_rows:
        lines.append(f"  Packet {pid}: {' -> '.join(path_nodes)}    RTT{pid} = {rtt_ms:.3f} ms")

    lines.extend([
        "",
        sep_minor,
        "【输出三：全网单条链路时延解算结果】",
        f"  已解算链路数      : {solved_links} / {total_links}",
        f"  ctrl_delay(ONOS, {sc_alias}) = {est_ctrl:.3f} ms",
        "",
    ])

    for edge in ordered_edges:
        est_val = est_delays[edge]
        lines.append(f"  link_delay({edge[0]}, {edge[1]}) = {est_val:.3f} ms")

    lines.append(sep_major)

    if baseline_delays is not None:
        abs_errors: list[float] = []
        compare_rows: list[str] = []
        for edge in ordered_edges:
            if edge not in baseline_delays:
                continue
            key_str = f"{edge[0]}-{edge[1]}"
            true_val = baseline_delays[edge]
            est_val = est_delays[edge]
            err = abs(est_val - true_val)
            abs_errors.append(err)
            compare_rows.append(
                f"  {key_str:<9s} | TCLink 真值 = {true_val:6.2f} ms | "
                f"插件解算 = {est_val:6.3f} ms | 绝对误差 = {err:5.3f} ms"
            )
        if compare_rows:
            lines.append("")
            lines.append("--- 真机 TCLink 设定时延 vs 插件主动探测解算时延逐边核对 ---")
            lines.extend(compare_rows)
            mean_err = sum(abs_errors) / len(abs_errors)
            max_err = max(abs_errors)
            lines.append("")
            lines.append(
                f"[SUMMARY] 平均绝对误差 (MAE) = {mean_err:.3f} ms | 最大绝对误差 = {max_err:.3f} ms"
            )

    return "\n".join(lines)


def _apply_weights_safe(
    graph: dict,
    link_delays_ms: dict[tuple[str, str], float],
) -> dict:
    """优先调用甲的 topo.apply_link_delays；若甲尚未实现则安全回退拷贝注入正权时延。"""
    try:
        return _topo.apply_link_delays(graph, link_delays_ms)
    except NotImplementedError:
        weighted: dict[str, dict[str, dict]] = {}
        for u, nbrs in graph.items():
            weighted[u] = {}
            for v, edge in nbrs.items():
                edge_copy = dict(edge)
                delay = link_delays_ms.get((u, v), link_delays_ms.get((v, u)))
                if delay is not None:
                    edge_copy["weight"] = max(0.01, float(delay))
                weighted[u][v] = edge_copy
        return weighted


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
    dijkstra = _load_dijkstra()

    # 构造纯跳数图（每条边 weight=1.0）和实测时延带权图
    hop_graph = {
        u: {v: {**dict(edge), "weight": 1.0} for v, edge in nbrs.items()}
        for u, nbrs in graph.items()
    }
    weighted_graph = _apply_weights_safe(graph, link_delays_ms)

    hop_res = dijkstra(hop_graph, src_dpid, dst_dpid)
    delay_res = dijkstra(weighted_graph, src_dpid, dst_dpid)
    if hop_res is None or delay_res is None:
        raise ValueError(f"No reachable route between {src_dpid} and {dst_dpid}")

    hop_route = list(hop_res["path"])
    delay_route = list(delay_res["path"])

    def _sum_route_delay(route: list[str]) -> float:
        total = 0.0
        for idx in range(len(route) - 1):
            u, v = route[idx], route[idx + 1]
            val = link_delays_ms.get((u, v), link_delays_ms.get((v, u)))
            if val is None:
                val = float(weighted_graph[u][v].get("weight", 1.0))
            total += float(val)
        return total

    return {
        "src": src_dpid,
        "dst": dst_dpid,
        "hop_route": hop_route,
        "hop_route_delay_ms": _sum_route_delay(hop_route),
        "delay_route": delay_route,
        "delay_route_delay_ms": _sum_route_delay(delay_route),
    }


def build_arg_parser() -> argparse.ArgumentParser:
    """构造应用平面时延展示 CLI 参数解析器。"""
    parser = argparse.ArgumentParser(
        prog="python3 project/application_plane/delay_cli.py",
        description="应用平面北向时延展示 CLI：拉取 ONOS 插件实测报告并演示跳数 vs 时延选路对比",
    )
    parser.add_argument(
        "--onos-url",
        type=str,
        default="http://127.0.0.1:8181",
        help="ONOS 北向 REST 基地址（默认: http://127.0.0.1:8181）",
    )
    parser.add_argument(
        "--user",
        type=str,
        default="onos",
        help="ONOS REST 用户名（默认: onos）",
    )
    parser.add_argument(
        "--password",
        type=str,
        default="rocks",
        help="ONOS REST 密码（默认: rocks）",
    )
    parser.add_argument(
        "--trigger",
        action="store_true",
        help="先 POST /onos/gwarp/probe/run 触发新一轮真实 Packet-Out 探测",
    )
    parser.add_argument(
        "--sc",
        type=str,
        default=None,
        help="可选指定接入交换机名（如 S3 或 of:0000000000000003）",
    )
    parser.add_argument(
        "--rounds",
        type=int,
        default=5,
        help="触发探测时的每包采样轮数（默认: 5）",
    )
    parser.add_argument(
        "--baseline",
        type=str,
        default=None,
        help="可选 Mininet TCLink 基线 JSON 路径（用于并列打印物理误差核对列）",
    )
    parser.add_argument(
        "--route-demo",
        action="store_true",
        help="额外拉取 /onos/v1/links 演示跳数 vs 实测时延选路对比",
    )
    return parser


def _select_best_demo_pair(
    graph: dict,
    link_delays_ms: dict[tuple[str, str], float],
) -> dict:
    ordered_nodes = sorted(graph.keys(), key=_switch_sort_key)
    if len(ordered_nodes) < 2:
        raise ValueError("Route demo requires at least 2 switches in graph")

    best = compare_hop_vs_delay_routing(graph, link_delays_ms, ordered_nodes[0], ordered_nodes[-1])
    if best["hop_route"] != best["delay_route"]:
        return best

    best_gain = best["hop_route_delay_ms"] - best["delay_route_delay_ms"]
    for i in range(len(ordered_nodes)):
        for j in range(i + 1, len(ordered_nodes)):
            cand = compare_hop_vs_delay_routing(graph, link_delays_ms, ordered_nodes[i], ordered_nodes[j])
            gain = cand["hop_route_delay_ms"] - cand["delay_route_delay_ms"]
            if cand["hop_route"] != cand["delay_route"] and gain > best_gain + 1e-6:
                best = cand
                best_gain = gain
    return best


def main(argv: list[str] | None = None) -> int:
    """拉取北向报告 -> 打印答辩三段式输出 -> 可选跳数 vs 时延选路对比。"""
    args = build_arg_parser().parse_args(argv)
    base = args.onos_url.rstrip("/")

    if args.trigger:
        req_body: dict[str, Any] = {"rounds": args.rounds, "timeoutMs": 1200}
        if args.sc:
            req_body["controllerSwitch"] = args.sc
        report = _http_json(
            "POST",
            f"{base}/onos/gwarp/probe/run",
            args.user,
            args.password,
            body=req_body,
        )
    else:
        report = _http_json(
            "GET",
            f"{base}/onos/gwarp/probe/delays",
            args.user,
            args.password,
        )

    baseline = None
    if args.baseline:
        baseline = json.loads(Path(args.baseline).read_text(encoding="utf-8"))

    print(format_probing_report(report, baseline=baseline))

    if args.route_demo:
        # 优先通过北向 /onos/v1/links + topo.build_graph 构图；兜底使用插件返回的真实端口 brainGraph
        graph: dict = {}
        try:
            links_payload = _http_json(
                "GET", f"{base}/onos/v1/links", args.user, args.password, timeout_sec=10.0
            )
            graph = _topo.build_graph(links_payload.get("links") or [])
        except Exception:
            graph = report.get("brainGraph") or {}

        if not graph:
            graph = report.get("brainGraph") or {}

        dev_to_alias = report.get("deviceToAlias") or {}
        alias_to_dev = {v: k for k, v in dev_to_alias.items()}
        link_delays_ms: dict[tuple[str, str], float] = {}
        for key_str, val in (report.get("estimatedDeviceLinkDelaysMs") or {}).items():
            if "<->" in key_str:
                u_dev, v_dev = key_str.split("<->", 1)
                link_delays_ms[(u_dev, v_dev)] = float(val)
                link_delays_ms[(v_dev, u_dev)] = float(val)
        if not link_delays_ms:
            for key_str, val in (report.get("estimatedLinkDelaysMs") or {}).items():
                if "-" in key_str:
                    ua, va = key_str.split("-", 1)
                    u_dev = alias_to_dev.get(ua, ua)
                    v_dev = alias_to_dev.get(va, va)
                    link_delays_ms[(u_dev, v_dev)] = float(val)
                    link_delays_ms[(v_dev, u_dev)] = float(val)

        comp = _select_best_demo_pair(graph, link_delays_ms)
        src_disp = dev_to_alias.get(comp["src"], comp["src"])
        dst_disp = dev_to_alias.get(comp["dst"], comp["dst"])
        hop_disp = [dev_to_alias.get(x, x) for x in comp["hop_route"]]
        delay_disp = [dev_to_alias.get(x, x) for x in comp["delay_route"]]
        saved = comp["hop_route_delay_ms"] - comp["delay_route_delay_ms"]
        pct = (saved / comp["hop_route_delay_ms"] * 100.0) if comp["hop_route_delay_ms"] > 0 else 0.0

        print("")
        print("【附加演示：应用平面 path.dijkstra() 跳数 vs 实测时延选路对比】")
        print(f"  测试通信端点      : {src_disp} -> {dst_disp} ({comp['src']} -> {comp['dst']})")
        print(
            f"  1) 按最少跳数选路 : {' -> '.join(hop_disp)} "
            f"({len(hop_disp) - 1} 跳, 实际总时延 = {comp['hop_route_delay_ms']:.3f} ms)"
        )
        print(
            f"  2) 按最低时延选路 : {' -> '.join(delay_disp)} "
            f"({len(delay_disp) - 1} 跳, 最低总时延 = {comp['delay_route_delay_ms']:.3f} ms)"
        )
        print(f"  选路时延收益      : 降低 {saved:.3f} ms ({pct:.1f}%)")
        print("=" * 78)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
