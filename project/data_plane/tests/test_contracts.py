"""数据平面冻结接口契约测试（纯标准库 unittest）。"""

from __future__ import annotations

import inspect
import unittest

from project.data_plane import (
    DEFAULT_SWITCH_COUNT,
    RandomTopologySpec,
    dpid_to_switch,
    mininet_runner,
    normalize_edge,
    switch_sort_key,
    switch_to_dpid,
    topology_generator,
)


class TestDataPlaneContracts(unittest.TestCase):
    def test_constants_and_helpers(self) -> None:
        self.assertEqual(DEFAULT_SWITCH_COUNT, 15)
        self.assertEqual(
            sorted(["S10", "S2", "S1", "S15"], key=switch_sort_key),
            ["S1", "S2", "S10", "S15"],
        )
        self.assertEqual(normalize_edge("S10", "S2"), ("S2", "S10"))
        self.assertEqual(switch_to_dpid("S15"), "of:000000000000000f")
        self.assertEqual(dpid_to_switch("of:0000000000000001"), "S1")
        with self.assertRaises(ValueError):
            normalize_edge("S3", "S3")

        spec = RandomTopologySpec(
            switches=["S1", "S2"],
            edges=[("S1", "S2")],
            adjacency={"S1": ["S2"], "S2": ["S1"]},
            controller_switch="S1",
            link_delays_ms={("S1", "S2"): 5.0},
        )
        self.assertEqual(spec.dpid_map, {})

    def test_frozen_signatures(self) -> None:
        expected = {
            topology_generator.generate_random_topology: [
                "num_switches",
                "extra_edge_prob",
                "link_delay_range_ms",
                "seed",
            ],
            topology_generator.save_topology_baseline: ["spec", "output_path"],
            mininet_runner.run_mininet_topology: [
                "spec",
                "controller_ip",
                "controller_port",
                "baseline_out",
                "hold_cli",
            ],
            mininet_runner.build_arg_parser: [],
            mininet_runner.main: ["argv"],
        }
        for func, params in expected.items():
            with self.subTest(function=f"{func.__module__}.{func.__name__}"):
                self.assertEqual(list(inspect.signature(func).parameters.keys()), params)


if __name__ == "__main__":
    unittest.main()
