"""应用平面新增北向时延接口的冻结契约测试（不连真实 ONOS）。"""

from __future__ import annotations

import inspect
import sys
import types
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1]
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

# 在未安装 aiohttp 的离线/Windows 环境下允许导入 onos_async 校验函数签名
if "aiohttp" not in sys.modules:
    try:
        import aiohttp  # noqa: F401
    except ImportError:
        fake = types.ModuleType("aiohttp")
        fake.ClientSession = object
        fake.ClientTimeout = object
        fake.BasicAuth = object
        fake.ClientError = Exception
        sys.modules["aiohttp"] = fake

import delay_cli  # noqa: E402
import onos_async  # noqa: E402
import topo  # noqa: E402


class TestApplicationDelayContracts(unittest.TestCase):
    def test_frozen_signatures(self) -> None:
        expected = {
            onos_async.fetch_plugin_link_delays: [],
            onos_async.fetch_plugin_probing_report: ["trigger_probe", "preferred_sc"],
            topo.apply_link_delays: ["graph", "link_delays_ms"],
            delay_cli.format_probing_report: ["report", "baseline"],
            delay_cli.compare_hop_vs_delay_routing: [
                "graph",
                "link_delays_ms",
                "src_dpid",
                "dst_dpid",
            ],
            delay_cli.build_arg_parser: [],
            delay_cli.main: ["argv"],
        }
        for func, params in expected.items():
            with self.subTest(function=f"{func.__module__}.{func.__name__}"):
                self.assertEqual(list(inspect.signature(func).parameters.keys()), params)


if __name__ == "__main__":
    unittest.main()
