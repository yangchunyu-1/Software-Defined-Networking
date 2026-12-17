#!/usr/bin/env python3
"""SDN 前端静态服务与真机 ONOS REST 桥接服务器（纯 Python 标准库，零外部依赖）。

用法：
    python3 project/frontend/server.py --port 8080

浏览器打开：
    http://127.0.0.1:8080
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import urllib.error
import urllib.request
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

FRONTEND_DIR = Path(__file__).resolve().parent


def _switch_sort_key(name: str) -> tuple[str, int, str]:
    m = re.match(r"^([A-Za-z_]+)(\d+)$", str(name))
    if m:
        return (m.group(1), int(m.group(2)), str(name))
    return (str(name), 0, str(name))


def _device_id_to_alias(dev_id: str) -> str:
    """将 of:0000000000000001 转为 S1，与 ProbePlannerSolver 命名一致。"""
    raw = str(dev_id)
    if raw.startswith("of:"):
        try:
            num = int(raw[3:], 16)
            if num > 0:
                return f"S{num}"
        except ValueError:
            pass
    return raw


def _normalize_edge(u: str, v: str) -> tuple[str, str]:
    return (u, v) if _switch_sort_key(u) <= _switch_sort_key(v) else (v, u)


def _onos_request(
    method: str,
    url: str,
    user: str,
    password: str,
    body: dict[str, Any] | None = None,
    timeout: float = 45.0,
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
    with opener.open(req, timeout=timeout) as resp:
        text = resp.read().decode("utf-8")
        return json.loads(text) if text.strip() else {}


class FrontendBridgeHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(FRONTEND_DIR), **kwargs)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8"))

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        if self.path == "/api/onos/topology":
            self._handle_onos_topology()
            return
        if self.path == "/api/onos/probe":
            self._handle_onos_probe()
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown endpoint: {self.path}"})

    def _handle_onos_topology(self) -> None:
        try:
            body = self._read_json()
            base = str(body.get("onosUrl") or "http://127.0.0.1:8181").rstrip("/")
            user = str(body.get("user") or "onos")
            password = str(body.get("password") or "rocks")

            dev_data = _onos_request("GET", f"{base}/onos/v1/devices", user, password, timeout=10.0)
            link_data = _onos_request("GET", f"{base}/onos/v1/links", user, password, timeout=10.0)

            dev_to_alias: dict[str, str] = {}
            for d in dev_data.get("devices", []):
                if d.get("available") and d.get("type") == "SWITCH":
                    did = str(d["id"])
                    dev_to_alias[did] = _device_id_to_alias(did)

            switches = sorted(dev_to_alias.values(), key=_switch_sort_key)
            edge_set: set[tuple[str, str]] = set()
            for link in link_data.get("links", []):
                if link.get("state") != "ACTIVE" or link.get("type") != "DIRECT":
                    continue
                src_dev = str(link["src"]["device"])
                dst_dev = str(link["dst"]["device"])
                if src_dev in dev_to_alias and dst_dev in dev_to_alias and src_dev != dst_dev:
                    edge_set.add(_normalize_edge(dev_to_alias[src_dev], dev_to_alias[dst_dev]))

            edges = [
                [u, v]
                for u, v in sorted(edge_set, key=lambda e: (_switch_sort_key(e[0]), _switch_sort_key(e[1])))
            ]
            self._send_json(HTTPStatus.OK, {"ok": True, "switches": switches, "edges": edges})
        except (urllib.error.URLError, urllib.error.HTTPError, OSError, ValueError) as exc:
            self._send_json(HTTPStatus.BAD_GATEWAY, {"ok": False, "error": str(exc)})

    def _handle_onos_probe(self) -> None:
        try:
            body = self._read_json()
            base = str(body.get("onosUrl") or "http://127.0.0.1:8181").rstrip("/")
            user = str(body.get("user") or "onos")
            password = str(body.get("password") or "rocks")
            sc = body.get("controllerSwitch")
            rounds = int(body.get("rounds") or 5)

            req_body: dict[str, Any] = {"rounds": rounds, "timeoutMs": 1000}
            if sc:
                req_body["controllerSwitch"] = str(sc)

            raw = _onos_request(
                "POST",
                f"{base}/onos/gwarp/probe/run",
                user,
                password,
                body=req_body,
                timeout=max(30.0, rounds * 5.0),
            )
            if not raw.get("ok"):
                self._send_json(HTTPStatus.BAD_GATEWAY, {"ok": False, "error": raw.get("error") or "Probe failed"})
                return

            dev_to_alias = {str(k): str(v) for k, v in (raw.get("deviceToAlias") or {}).items()}
            switches = sorted(dev_to_alias.values(), key=_switch_sort_key)

            edge_set: set[tuple[str, str]] = set()
            for u_dev, nbrs in (raw.get("brainGraph") or {}).items():
                u_alias = dev_to_alias.get(u_dev, _device_id_to_alias(u_dev))
                for v_dev in (nbrs or {}).keys():
                    v_alias = dev_to_alias.get(v_dev, _device_id_to_alias(v_dev))
                    if u_alias != v_alias:
                        edge_set.add(_normalize_edge(u_alias, v_alias))

            edges = [
                [u, v]
                for u, v in sorted(edge_set, key=lambda e: (_switch_sort_key(e[0]), _switch_sort_key(e[1])))
            ]

            measurements = []
            for item in raw.get("measurements") or []:
                measurements.append(
                    {
                        "packetId": int(item["packetId"]),
                        "category": str(item["category"]),
                        "targetEdge": item.get("targetEdge"),
                        "path": [str(x) for x in item.get("path", [])],
                        "rttMs": float(item["rttMs"]),
                    }
                )
            measurements.sort(key=lambda m: m["packetId"])

            est_links = {
                str(k): float(v) for k, v in (raw.get("estimatedLinkDelaysMs") or {}).items()
            }
            result = {
                "estimatedCtrlDelayMs": float(raw.get("estimatedCtrlDelayMs", 0.0)),
                "estimatedLinkDelaysMs": est_links,
                "matrixRank": int(raw.get("matrixRank", 0)),
                "numUnknowns": int(raw.get("numUnknowns", 0)),
                "maxResidualMs": float(raw.get("maxResidualMs", 0.0)),
            }

            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "switches": switches,
                    "edges": edges,
                    "controllerSwitch": str(raw.get("controllerSwitchAlias") or sc or ""),
                    "measurements": measurements,
                    "result": result,
                    "durationMs": int(raw.get("durationMs", 0)),
                },
            )
        except (urllib.error.URLError, urllib.error.HTTPError, OSError, ValueError) as exc:
            self._send_json(HTTPStatus.BAD_GATEWAY, {"ok": False, "error": str(exc)})


def main() -> None:
    parser = argparse.ArgumentParser(description="SDN 前端控制台服务与 ONOS 桥接代理")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=8080, help="监听端口（默认 8080）")
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), FrontendBridgeHandler)
    print(f"[SDN Frontend] 服务已启动: http://{args.host}:{args.port}")
    print(f"[SDN Frontend] 静态目录: {FRONTEND_DIR}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[SDN Frontend] 服务已停止")


if __name__ == "__main__":
    main()
