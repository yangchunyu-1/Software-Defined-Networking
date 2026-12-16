#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
真机主动发包链路时延测量实验拓扑（Mininet + OpenFlow 1.3 + TCLink netem 真实时延）。

功能：
  1. 构建带环路的多交换机随机（或固定种子可复现）连通拓扑（支持 5~15 台 OVS 交换机）；
  2. 用 Linux tc netem (TCLink) 为每条物理链路注入真实的毫秒级单跳延迟；
  3. 等待 ONOS 发现全部交换机与双向 DIRECT 链路；
  4. 支持直接调用插件北向 REST 测时延，或保持拓扑存活（--skip-probe --hold）交由应用平面
     `project/application_plane/delay_cli.py` 触发探测与选路对比。
"""

import argparse
import base64
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request

try:
    from mininet.link import TCLink
    from mininet.log import setLogLevel
    from mininet.net import Mininet
    from mininet.node import OVSSwitch, RemoteController
except ImportError:
    sys.exit("Mininet 未安装：sudo apt install -y mininet")

setLogLevel("warning")


def http_json(method, url, user, pwd, body=None, timeout=30):
    req = urllib.request.Request(url, method=method)
    tok = base64.b64encode(("%s:%s" % (user, pwd)).encode()).decode()
    req.add_header("Authorization", "Basic " + tok)
    req.add_header("Accept", "application/json")
    data = None
    if body is not None:
        raw = json.dumps(body).encode("utf-8")
        req.add_header("Content-Type", "application/json")
        data = raw
    with urllib.request.urlopen(req, data=data, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def build_connected_graph(num_switches, extra_prob, seed):
    rng = random.Random(seed)
    nodes = list(range(1, num_switches + 1))
    shuffled = list(nodes)
    rng.shuffle(shuffled)
    edges = set()
    for i in range(1, num_switches):
        u = rng.choice(shuffled[:i])
        v = shuffled[i]
        edges.add((min(u, v), max(u, v)))

    candidates = []
    for i in range(1, num_switches + 1):
        for j in range(i + 1, num_switches + 1):
            if (i, j) not in edges:
                candidates.append((i, j))

    extra = []
    rem = []
    for e in candidates:
        if rng.random() < extra_prob:
            extra.append(e)
        else:
            rem.append(e)
    if num_switches >= 4 and len(extra) < 2:
        extra.extend(rng.sample(rem, min(2 - len(extra), len(rem))))
    edges.update(extra)

    sorted_edges = sorted(edges)
    true_delays_ms = {}
    for e in sorted_edges:
        true_delays_ms[e] = float(rng.randint(4, 20))
    return sorted_edges, true_delays_ms


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ctrl", default="127.0.0.1")
    ap.add_argument("--ofport", type=int, default=6653)
    ap.add_argument("--restport", type=int, default=8181)
    ap.add_argument("--user", default="onos")
    ap.add_argument("--pwd", default="rocks")
    ap.add_argument("--switches", type=int, default=6, help="交换机数量（如 6 或 15）")
    ap.add_argument("--extra-prob", type=float, default=0.20)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--rounds", type=int, default=5)
    ap.add_argument("--sc", default="", help="可选指定接入交换机，如 S1；留空则由插件随机选")
    ap.add_argument("--out-json", default="", help="可选将验收结果写入 JSON 文件")
    ap.add_argument("--truth-out", default="", help="可选将 TCLink 设定真值单独写入 JSON")
    ap.add_argument("--skip-probe", action="store_true", help="仅启动并等待拓扑收敛，交由外部 delay_cli.py 触发探测")
    ap.add_argument("--hold", type=int, default=0, help="保持 Mininet 拓扑存活秒数")
    ap.add_argument("--break-non-tree", action="store_true", help="首次探测后随机断开一条非树边，验证 LinkListener 防抖自动重测")
    args = ap.parse_args()

    os.environ["no_proxy"] = os.environ["NO_PROXY"] = "*"
    edges, true_delays_ms = build_connected_graph(args.switches, args.extra_prob, args.seed)
    expected_directed_links = 2 * len(edges)

    os.system("mn -c >/dev/null 2>&1")
    net = Mininet(controller=RemoteController, switch=OVSSwitch, link=TCLink, build=False)
    net.addController("c0", controller=RemoteController, ip=args.ctrl, port=args.ofport)

    sw_objs = {}
    for i in range(1, args.switches + 1):
        dpid = "%016x" % i
        sw_objs[i] = net.addSwitch("s%d" % i, dpid=dpid, protocols="OpenFlow13")

    for (u, v) in edges:
        d_ms = true_delays_ms[(u, v)]
        net.addLink(sw_objs[u], sw_objs[v], cls=TCLink, delay="%.1fms" % d_ms)

    net.build()
    net.start()

    base_v1 = "http://%s:%d/onos/v1" % (args.ctrl, args.restport)
    base_gwarp = "http://%s:%d/onos/gwarp" % (args.ctrl, args.restport)

    try:
        ready = False
        for _ in range(30):
            time.sleep(1.5)
            try:
                _, dev_data = http_json("GET", base_v1 + "/devices", args.user, args.pwd)
                _, link_data = http_json("GET", base_v1 + "/links", args.user, args.pwd)
                avail_sw = [
                    d for d in dev_data.get("devices", [])
                    if d.get("available") and d.get("type") == "SWITCH"
                ]
                active_links = [
                    l for l in link_data.get("links", [])
                    if l.get("state") == "ACTIVE" and l.get("type") == "DIRECT"
                ]
                if len(avail_sw) == args.switches and len(active_links) == expected_directed_links:
                    ready = True
                    break
            except Exception:
                pass

        if not ready:
            print("[FAIL] ONOS 拓扑未在预期时间内完全收敛")
            sys.exit(2)

        print("[OK] Mininet 真机拓扑已就绪: %d 台 OVS 交换机, %d 条无向 TCLink 链路 (%d 条有向)"
              % (args.switches, len(edges), expected_directed_links))
        sys.stdout.flush()

        if args.truth_out:
            truth_map = {"S%d-S%d" % (u, v): true_delays_ms[(u, v)] for (u, v) in edges}
            with open(args.truth_out, "w", encoding="utf-8") as tfp:
                json.dump({"trueDelaysMs": truth_map}, tfp, ensure_ascii=False, indent=2)

        if args.skip_probe:
            if args.hold > 0:
                print("[HOLD] 拓扑保持存活 %d 秒，外部可执行 python3 project/application_plane/delay_cli.py --trigger ..." % args.hold)
                sys.stdout.flush()
                time.sleep(args.hold)
            return

        req_body = {"rounds": args.rounds, "timeoutMs": 1200}
        if args.sc:
            req_body["controllerSwitch"] = args.sc
        elif args.seed is not None:
            req_body["seed"] = args.seed

        status_code, probe_res = http_json(
            "POST", base_gwarp + "/probe/run", args.user, args.pwd, body=req_body, timeout=60
        )
        if status_code != 200 or not probe_res.get("ok"):
            print("[FAIL] /onos/gwarp/probe/run 返回异常:", status_code, probe_res)
            sys.exit(3)

        print(probe_res.get("report", ""))
        print("\n--- 真机 TCLink 设定时延 vs 插件主动探测解算时延逐边核对 ---")
        est_map = probe_res.get("estimatedLinkDelaysMs", {})
        errors = []
        for (u, v) in edges:
            key = "S%d-S%d" % (u, v)
            true_v = true_delays_ms[(u, v)]
            est_v = float(est_map[key])
            err = abs(est_v - true_v)
            errors.append(err)
            print("  %-9s | TCLink 真值 = %6.2f ms | 插件解算 = %6.3f ms | 绝对误差 = %5.3f ms"
                  % (key, true_v, est_v, err))

        max_err = max(errors) if errors else 0.0
        mean_err = (sum(errors) / len(errors)) if errors else 0.0
        print("\n[SUMMARY] 平均绝对误差 (MAE) = %.3f ms | 最大绝对误差 = %.3f ms" % (mean_err, max_err))

        time.sleep(1.0)
        _, flows_data = http_json("GET", base_v1 + "/flows", args.user, args.pwd)
        leaked_probe_flows = [
            f for f in flows_data.get("flows", [])
            if "88b5" in json.dumps(f).lower()
        ]
        print("[CLEANUP] 探测结束后残留 0x88b5 临时流表数: %d" % len(leaked_probe_flows))

        if args.out_json:
            summary = {
                "ok": True,
                "numSwitches": args.switches,
                "numLinks": len(edges),
                "meanAbsErrorMs": mean_err,
                "maxAbsErrorMs": max_err,
                "leakedProbeFlows": len(leaked_probe_flows),
                "probeResponse": probe_res,
                "trueDelaysMs": {"S%d-S%d" % (u, v): true_delays_ms[(u, v)] for (u, v) in edges},
            }
            with open(args.out_json, "w", encoding="utf-8") as fp:
                json.dump(summary, fp, ensure_ascii=False, indent=2)

        if len(leaked_probe_flows) != 0:
            sys.exit(4)

        if args.break_non_tree:
            non_tree = [
                m.get("targetEdge")
                for m in probe_res.get("measurements", [])
                if m.get("category") == "fundamental_cycle" and m.get("targetEdge")
            ]
            if not non_tree:
                print("[FAIL] 当前拓扑没有非树边可供断链实验")
                sys.exit(5)
            rng_fault = random.Random(args.seed if args.seed is not None else 2026)
            victim = rng_fault.choice(non_tree)
            u_alias, v_alias = victim.split("-")
            u_sw = "s" + u_alias[1:]
            v_sw = "s" + v_alias[1:]
            _, st_before = http_json("GET", base_gwarp + "/status", args.user, args.pwd)
            print("\n============================================================")
            print("[FAULT-TEST] 随机选中非树边 %s (%s <-> %s)，执行断链..." % (victim, u_sw, v_sw))
            print("  断链前 status: topoVersion=%s, topoEventCount=%s, autoReprobeCount=%s, latestNumLinks=%s"
                  % (st_before.get("topologyVersion"), st_before.get("topoEventCount"),
                     st_before.get("autoReprobeCount"), st_before.get("latestNumLinks")))
            net.configLinkStatus(u_sw, v_sw, "down")

            # 等待 ONOS LinkListener 感知断链 + 防抖窗口到期 + 自动重测完成
            recovered = None
            for _ in range(25):
                time.sleep(0.6)
                try:
                    code_after, delays_after = http_json("GET", base_gwarp + "/probe/delays", args.user, args.pwd)
                    if code_after == 200 and delays_after.get("numLinks") == len(edges) - 1:
                        recovered = delays_after
                        break
                except urllib.error.HTTPError as he:
                    # 404 表示断链后旧缓存已立即失效、正在防抖/重测中
                    if he.code == 404:
                        continue
                except Exception:
                    pass

            if recovered is None:
                print("[FAIL] 断链后未在预期时间内收到 LinkListener 防抖自动重测的新结果")
                sys.exit(6)

            _, st_after = http_json("GET", base_gwarp + "/status", args.user, args.pwd)
            print("[FAULT-OK] LinkListener + 防抖自动重测成功！")
            print("  断链后 status: topoVersion=%s, topoEventCount=%s, autoReprobeCount=%s, latestNumLinks=%s"
                  % (st_after.get("topologyVersion"), st_after.get("topoEventCount"),
                     st_after.get("autoReprobeCount"), st_after.get("latestNumLinks")))
            print("  断链后新权重图链路数: %d (原 %d), 已解算: %d, 断链边 %s 是否已移除: %s"
                  % (recovered.get("numLinks"), len(edges), recovered.get("solvedLinks"),
                     victim, victim not in recovered.get("estimatedLinkDelaysMs", {})))

            time.sleep(0.8)
            _, flows_after = http_json("GET", base_v1 + "/flows", args.user, args.pwd)
            leaked_after = [
                f for f in flows_after.get("flows", [])
                if "88b5" in json.dumps(f).lower()
            ]
            print("[FAULT-CLEANUP] 断链自动重测后残留 0x88b5 临时流表数: %d" % len(leaked_after))
            if len(leaked_after) != 0:
                sys.exit(7)
    finally:
        net.stop()
        os.system("mn -c >/dev/null 2>&1")


if __name__ == "__main__":
    main()
