"""全链路集成测试（mock ONOS）· 乙的联调预演脚本。

用法：cd brain && python tests/e2e_full_chain.py
本机没有 ONOS/Mininet 时，用本脚本顶在 127.0.0.1:8181 模拟 ONOS 北向 REST，
其余环节全部跑真实代码：真 main.py 轮询、真 topo、真 path.dijkstra、
真 flow.install_path/uninstall/affected/recompute、真 HTTP API。

模拟行为按 docs/02 §2.4/§2.5 的 ✅ 实测结论复刻：
  * POST /flows/{id} -> 201 空 body（无 flowId，强制走 GET 反查）
  * DELETE /flows/{id}/{flowId} -> 204（立即生效）
  * GET /flows/{id} 忽略 appId 过滤（返回该设备全部流表）
  * 断链 = /links 里 state 变为 INACTIVE（topo.build_graph 过滤触发点）
拓扑为三角菱形（S1-S2、S2-S3、S1-S3），可验证「断直连边 -> 重算绕行 -> 恢复 -> 再切回」。

验证的 FR：06/07/08/09/10/11。退出码 0 = 全链路 PASS。
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from aiohttp import web

# ------------------------------------------------------------------ 拓扑定义
S1 = "of:0000000000000001"
S2 = "of:0000000000000002"
S3 = "of:0000000000000003"
BRAIN = "http://127.0.0.1:8000"
MOCK_PORT = 8181  # 必须 == config.ONOS_PORT， brains 端零配置

# (u, u_port, v, v_port) —— 每条物理链路双向各报一次
PHYS_LINKS = [
    (S1, 1, S2, 1),
    (S2, 2, S3, 1),
    (S1, 2, S3, 2),
]
HOSTS = [  # (ip, dpid, port)
    ("10.0.0.1", S1, 3),
    ("10.0.0.2", S2, 3),
    ("10.0.0.4", S3, 3),
]

LINK_UP: dict[frozenset, bool] = {frozenset((u, v)): True for u, _, v, _ in PHYS_LINKS}
FLOWS: dict[str, list[dict]] = {}
FLOW_SEQ = {"n": 0}


def _devices_payload() -> dict:
    return {
        "devices": [
            {"id": d, "type": "SWITCH", "available": True}
            for d in (S1, S2, S3)
        ]
    }


def _links_payload() -> dict:
    links = []
    for u, up, v, vp in PHYS_LINKS:
        state = "ACTIVE" if LINK_UP[frozenset((u, v))] else "INACTIVE"
        links.append(
            {"src": {"port": str(up), "device": u},
             "dst": {"port": str(vp), "device": v},
             "type": "DIRECT", "state": state}
        )
        links.append(
            {"src": {"port": str(vp), "device": v},
             "dst": {"port": str(up), "device": u},
             "type": "DIRECT", "state": state}
        )
    return {"links": links}


def _hosts_payload() -> dict:
    return {
        "hosts": [
            {"id": f"00:00:00:00:00:{ip[-1]}/None", "mac": f"00:00:00:00:00:{ip[-1]}",
             "ipAddresses": [ip],
             "locations": [{"elementId": dpid, "port": str(port)}]}
            for ip, dpid, port in HOSTS
        ]
    }


# ------------------------------------------------------------------ mock ONOS 路由
async def h_devices(_req: web.Request) -> web.Response:
    return web.json_response(_devices_payload())


async def h_links(_req: web.Request) -> web.Response:
    return web.json_response(_links_payload())


async def h_hosts(_req: web.Request) -> web.Response:
    return web.json_response(_hosts_payload())


async def h_flows_get(req: web.Request) -> web.Response:
    # 按 docs/02 §2.4 实测：GET ?appId= 不过滤，返回该设备全部流表。
    return web.json_response({"flows": FLOWS.get(req.match_info["device_id"], [])})


async def h_flows_post(req: web.Request) -> web.Response:
    body = await req.json()
    FLOW_SEQ["n"] += 1
    fid = str(FLOW_SEQ["n"])
    FLOWS.setdefault(req.match_info["device_id"], []).append(
        {"id": fid, "priority": body.get("priority"),
         "selector": body.get("selector"), "treatment": body.get("treatment")}
    )
    # 按 docs/02 §2.4 实测：201、空 body、不带 flowId。
    return web.Response(status=201)


async def h_flows_delete(req: web.Request) -> web.Response:
    device_id, fid = req.match_info["device_id"], req.match_info["flow_id"]
    bucket = FLOWS.get(device_id, [])
    before = len(bucket)
    FLOWS[device_id] = [f for f in bucket if f["id"] != fid]
    if len(FLOWS[device_id]) == before:
        return web.json_response({"error": "not found"}, status=404)
    return web.Response(status=204)  # 实测：204 空 body


async def h_test_link(req: web.Request) -> web.Response:
    body = await req.json()
    key = frozenset((body["u"], body["v"]))
    if key not in LINK_UP:
        return web.json_response({"error": "unknown link"}, status=404)
    LINK_UP[key] = bool(body["enabled"])
    return web.json_response({"ok": True})


async def h_test_state(_req: web.Request) -> web.Response:
    return web.json_response(
        {"flows": {k: list(v) for k, v in FLOWS.items()},
         "links_up": {"|".join(sorted(k)): v for k, v in LINK_UP.items()}}
    )


def start_mock_onos() -> None:
    app = web.Application()
    app.router.add_get("/onos/v1/devices", h_devices)
    app.router.add_get("/onos/v1/links", h_links)
    app.router.add_get("/onos/v1/hosts", h_hosts)
    app.router.add_get("/onos/v1/flows/{device_id}", h_flows_get)
    app.router.add_post("/onos/v1/flows/{device_id}", h_flows_post)
    app.router.add_delete("/onos/v1/flows/{device_id}/{flow_id}", h_flows_delete)
    app.router.add_post("/_test/link", h_test_link)
    app.router.add_get("/_test/state", h_test_state)

    def _run() -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        runner = web.AppRunner(app)
        loop.run_until_complete(runner.setup())
        site = web.TCPSite(runner, "127.0.0.1", MOCK_PORT)
        loop.run_until_complete(site.start())
        loop.run_forever()

    threading.Thread(target=_run, daemon=True).start()


# 不走系统代理：urllib 默认会吃 http_proxy，把 127.0.0.1 请求发给代理直接 502。
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


# ------------------------------------------------------------------ 测试辅助
def http_req(method: str, url: str, body: dict | None = None) -> dict | None:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        resp = _OPENER.open(req, timeout=5)
    except urllib.error.HTTPError as exc:  # 4xx/5xx 也是有效响应（如 409 already_exists）
        text = exc.read().decode()
        return json.loads(text) if text.strip() else None
    with resp:
        text = resp.read().decode()
    return json.loads(text) if text.strip() else None


def wait_until(fn, timeout: float, desc: str, interval: float = 1.0) -> None:
    deadline = time.time() + timeout
    last_err = None
    while time.time() < deadline:
        try:
            if fn():
                return
        except Exception as exc:  # noqa: BLE001 —— 轮询期服务可能暂时没就绪
            last_err = exc
        time.sleep(interval)
    raise AssertionError(f"timeout({timeout}s): {desc} ; last_error={last_err!r}")


def brain_state() -> dict:
    return http_req("GET", BRAIN + "/api/state")


def find_pair(paths: list[dict], src: str, dst: str) -> dict | None:
    for p in paths:
        if p["src"] == src and p["dst"] == dst:
            return p
    return None


def mock_rules(dst_ip: str) -> list[tuple]:
    """从 mock 流表提取所有目的为 dst_ip 的规则：(device, in_port, out_port, priority)。"""
    out = []
    for device, flows in http_req("GET", f"http://127.0.0.1:{MOCK_PORT}/_test/state")["flows"].items():
        for f in flows:
            crit = {c["type"]: c for c in f["selector"]["criteria"]}
            inst = {i["type"]: i for i in f["treatment"]["instructions"]}
            if crit.get("IPV4_DST", {}).get("ip", "").split("/")[0] == dst_ip:
                out.append((device, crit["IN_PORT"]["port"],
                            inst["OUTPUT"]["port"], f["priority"]))
    return sorted(out)


def rule_key(device: str, in_port: int, out_port: int) -> tuple:
    return (device, str(in_port), str(out_port))


# ------------------------------------------------------------------ 主流程
def main() -> int:
    print("== 全链路集成测试（mock ONOS @ 8181 + 真 brain @ 8000）==")
    start_mock_onos()
    time.sleep(0.5)
    http_req("GET", f"http://127.0.0.1:{MOCK_PORT}/_test/state")
    print("[1] mock ONOS 就绪")

    log_file = Path(__file__).parent / "_e2e_main.log"
    proc = subprocess.Popen(
        [sys.executable, "main.py"], cwd=Path(__file__).parent.parent,
        stdout=open(log_file, "w"), stderr=subprocess.STDOUT,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    try:
        # ---- FR-01/02/03：轮询建图
        wait_until(
            lambda: len(brain_state()["graph"]) == 3 and len(brain_state()["hosts"]) == 3,
            25, "brain 轮询建图（3 交换机 3 主机）")
        print("[2] 轮询建图 OK：3 switches, 3 hosts")

        # ---- FR-06/07/08：算路下发（直连边更短，cost=1）
        r1 = http_req("POST", BRAIN + "/api/route",
                      {"src": "10.0.0.1", "dst": "10.0.0.4"})
        assert r1 == {"ok": True, "path": [S1, S3], "cost": 1}, f"pair1 返回异常: {r1}"
        r2 = http_req("POST", BRAIN + "/api/route",
                      {"src": "10.0.0.1", "dst": "10.0.0.2"})
        assert r2 == {"ok": True, "path": [S1, S2], "cost": 1}, f"pair2 返回异常: {r2}"
        print("[3] 两对下发 OK：pair1=[S1,S3] pair2=[S1,S2]，deployed 各 2 条 flowId")

        # ---- FR-08：流表真的进了 mock ONOS（反查 flowId 成功）
        assert len(mock_rules("10.0.0.4")) == 2, mock_rules("10.0.0.4")
        assert len(mock_rules("10.0.0.2")) == 2, mock_rules("10.0.0.2")
        assert rule_key(S1, 3, 2) in [r[:3] for r in mock_rules("10.0.0.4")]
        assert rule_key(S3, 2, 3) in [r[:3] for r in mock_rules("10.0.0.4")]
        print("[4] 流表落库 OK：GET 反查拿到 flowId，S1/S3 各一条")

        # ---- FR-10：断直连边 -> 自动重算绕行
        http_req("POST", f"http://127.0.0.1:{MOCK_PORT}/_test/link",
                 {"u": S1, "v": S3, "enabled": False})
        wait_until(
            lambda: (find_pair(brain_state()["paths"], "10.0.0.1", "10.0.0.4") or {}).get("path") == [S1, S2, S3],
            25, "断链后 pair1 重算为 [S1,S2,S3]")
        d = http_req("GET", BRAIN + "/api/diff")
        assert d["edges_removed"] == [[S1, S3]], f"A3 判据失败: {d['edges_removed']}"
        print("[5] 断链重算 OK：edges_removed 长度 1（A3 判据），pair1 切到 [S1,S2,S3]")

        # ---- FR-10：旧规则已删、新规则已装（先下新再删旧，priority 40001）
        r = {r[:3]: r[3] for r in mock_rules("10.0.0.4")}
        assert rule_key(S1, 3, 1) in r and r[rule_key(S1, 3, 1)] == 40001
        assert rule_key(S2, 1, 2) in r and r[rule_key(S2, 1, 2)] == 40001
        assert rule_key(S3, 1, 3) in r and r[rule_key(S3, 1, 3)] == 40001
        assert rule_key(S1, 3, 2) not in r, "旧规则未删除"
        assert rule_key(S3, 2, 3) not in r, "旧规则未删除"
        print("[6] 规则切换 OK：priority 40001 新路径三条已装，旧两条已精确删除")

        # ---- FR-11：pair2 未受影响，不被重下（priority 仍是 40000）
        r2rules = {r[:3]: r[3] for r in mock_rules("10.0.0.2")}
        assert r2rules.get(rule_key(S1, 3, 1)) == 40000
        assert r2rules.get(rule_key(S2, 1, 3)) == 40000
        print("[7] 多对隔离 OK：pair2 规则原样未动")

        # ---- FR-10：链路恢复 -> 重算切回更短路（priority 40002）
        http_req("POST", f"http://127.0.0.1:{MOCK_PORT}/_test/link",
                 {"u": S1, "v": S3, "enabled": True})
        wait_until(
            lambda: (find_pair(brain_state()["paths"], "10.0.0.1", "10.0.0.4") or {}).get("path") == [S1, S3],
            25, "恢复后 pair1 切回 [S1,S3]")
        r = {r[:3]: r[3] for r in mock_rules("10.0.0.4")}
        assert rule_key(S1, 3, 2) in r and r[rule_key(S1, 3, 2)] == 40002
        assert rule_key(S3, 2, 3) in r and r[rule_key(S3, 2, 3)] == 40002
        assert rule_key(S2, 1, 2) not in r, "绕行规则未清理"
        print("[8] 链路恢复 OK：pair1 切回 [S1,S3]（priority 40002），绕行规则已清理")

        # ---- FR-09：精确删除 pair1，pair2 不受影响（A5 判据）
        assert http_req("DELETE", BRAIN + "/api/route",
                        {"src": "10.0.0.1", "dst": "10.0.0.4"}) == {"ok": True}
        assert mock_rules("10.0.0.4") == [], "pair1 流表未删净"
        assert len(mock_rules("10.0.0.2")) == 2, "pair2 被误删"
        paths = brain_state()["paths"]
        assert find_pair(paths, "10.0.0.1", "10.0.0.4") is None
        assert find_pair(paths, "10.0.0.1", "10.0.0.2") is not None
        print("[9] 精确删除 OK：pair1 流表删净（A5 判据），pair2 完好")

        # ---- 重复下发守卫：同一 key 再发应被拒（409）
        st = http_req("POST", BRAIN + "/api/route",
                      {"src": "10.0.0.1", "dst": "10.0.0.2"})
        assert st["error"] == "already_exists", st
        print("[10] 重复下发守卫 OK：409 already_exists")

        print("\n== E2E PASS：全链路 10 项验证全部通过 ==")
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        print(f"（brain 服务已停止，日志见 {log_file}）")


if __name__ == "__main__":
    sys.exit(main())
