"""冻结接口契约测试与后续端到端验收测试（仅使用 Python 标准库 unittest）。

使用方式：
    python3 -m unittest probing_sim/tests/test_contracts.py -v

说明：
- TestFrozenModelsAndSignatures：立刻运行并通过，确保三人不改坏冻结的模型与函数签名；
- TestEndToEndWhenImplemented：在 TODO 尚未完成时自动跳过（SKIP）；
  三人各自写完实现后，同一条命令将自动检验连通性、随机性、满秩性与解算精度。
"""

from __future__ import annotations

import inspect
import unittest

from probing_sim import (
    CONTROL_NODE,
    DEFAULT_SWITCH_COUNT,
    TopologyGraph,
    cli,
    dpid_to_switch,
    normalize_edge,
    output,
    planner,
    solver,
    switch_sort_key,
    switch_to_dpid,
    topology,
)


class TestFrozenModelsAndSignatures(unittest.TestCase):
    """校验冻结的基础规范与全部公共函数签名。"""

    def test_constants(self) -> None:
        self.assertEqual(CONTROL_NODE, "ONOS")
        self.assertEqual(DEFAULT_SWITCH_COUNT, 15)

    def test_switch_sort_key_natural_order(self) -> None:
        raw = ["S10", "S2", "S1", "S15", "S3"]
        ordered = sorted(raw, key=switch_sort_key)
        self.assertEqual(ordered, ["S1", "S2", "S3", "S10", "S15"])

    def test_normalize_edge_and_reject_self_loop(self) -> None:
        self.assertEqual(normalize_edge("S10", "S2"), ("S2", "S10"))
        self.assertEqual(normalize_edge("S1", "S15"), ("S1", "S15"))
        with self.assertRaises(ValueError):
            normalize_edge("S5", "S5")
        with self.assertRaises(ValueError):
            normalize_edge("", "S2")

    def test_switch_dpid_conversion_and_topology_defaults(self) -> None:
        self.assertEqual(switch_to_dpid("S1"), "of:0000000000000001")
        self.assertEqual(switch_to_dpid("S15"), "of:000000000000000f")
        self.assertEqual(dpid_to_switch("of:000000000000000f"), "S15")
        self.assertEqual(dpid_to_switch("s3"), "S3")
        with self.assertRaises(ValueError):
            switch_to_dpid("invalid")
        with self.assertRaises(ValueError):
            dpid_to_switch("of:xyz")

        topo = TopologyGraph(
            switches=["S1", "S2"],
            edges=[("S1", "S2")],
            adjacency={"S1": ["S2"], "S2": ["S1"]},
            controller_switch="S1",
        )
        self.assertEqual(topo.dpid_map, {})
        self.assertEqual(topo.port_map, {})

    def test_frozen_function_signatures(self) -> None:
        expected_signatures = {
            # 甲：topology.py
            topology.generate_random_network: [
                "num_switches",
                "extra_edge_prob",
                "link_delay_range_ms",
                "ctrl_delay_range_ms",
                "seed",
            ],
            topology.simulate_probe_rtts: [
                "network",
                "plan",
                "jitter_std_ms",
                "seed",
            ],
            topology.export_to_brain_graph: [
                "topology",
                "link_delays_ms",
            ],
            topology.run_mininet_topology: [
                "network",
                "controller_ip",
                "controller_port",
                "ground_truth_out",
                "hold_cli",
            ],
            topology.fetch_onos_delay_report: [
                "onos_url",
                "auth",
                "trigger_probe",
            ],
            # 乙：planner.py & solver.py
            planner.build_bfs_spanning_tree: ["topology"],
            planner.trace_tree_path: ["parent_map", "root", "target"],
            planner.plan_probing_paths: ["topology"],
            solver.build_linear_system: ["topology", "plan", "measurements"],
            solver.solve_linear_least_squares: ["matrix_a", "vector_r", "tol"],
            solver.solve_link_delays: ["topology", "plan", "measurements"],
            # 丙：output.py & cli.py
            output.format_probing_report: [
                "topology",
                "plan",
                "measurements",
                "result",
                "ground_truth",
            ],
            output.compare_hop_vs_delay_routing: [
                "topology",
                "estimated_delays_ms",
                "src_switch",
                "dst_switch",
            ],
            cli.build_arg_parser: [],
            cli.run_demo: ["argv"],
        }
        for func, expected_params in expected_signatures.items():
            with self.subTest(function=f"{func.__module__}.{func.__name__}"):
                actual_params = list(inspect.signature(func).parameters.keys())
                self.assertEqual(actual_params, expected_params)


class TestEndToEndWhenImplemented(unittest.TestCase):
    """随着甲、乙、丙逐步填完 TODO，本组用例将自动从 SKIP 变为 PASS。"""

    def _run_or_skip(self, fn):
        try:
            return fn()
        except NotImplementedError as exc:
            self.skipTest(str(exc))

    def test_topology_connectivity_and_randomness(self) -> None:
        net1 = self._run_or_skip(lambda: topology.generate_random_network(num_switches=15))
        net2 = self._run_or_skip(lambda: topology.generate_random_network(num_switches=15))
        self.assertEqual(len(net1.topology.switches), 15)
        self.assertEqual(len(net2.topology.switches), 15)
        self.assertIn(net1.topology.controller_switch, net1.topology.switches)
        self.assertIn(net2.topology.controller_switch, net2.topology.switches)
        self.assertNotEqual(
            (net1.topology.edges, net1.topology.controller_switch),
            (net2.topology.edges, net2.topology.controller_switch),
        )

    def test_full_probing_pipeline_zero_noise_accuracy(self) -> None:
        net = self._run_or_skip(
            lambda: topology.generate_random_network(num_switches=15, seed=2026)
        )
        plan = self._run_or_skip(lambda: planner.plan_probing_paths(net.topology))
        self.assertEqual(plan.total_packets, len(net.topology.edges) + 1)
        self.assertEqual(set(plan.covered_edges), set(net.topology.edges))

        measurements = self._run_or_skip(
            lambda: topology.simulate_probe_rtts(net, plan, jitter_std_ms=0.0)
        )
        result = self._run_or_skip(
            lambda: solver.solve_link_delays(net.topology, plan, measurements)
        )
        self.assertEqual(result.matrix_rank, result.num_unknowns)
        self.assertLess(result.max_residual_ms, 1e-6)
        self.assertAlmostEqual(result.estimated_ctrl_delay_ms, net.true_ctrl_delay_ms, places=6)
        for edge, true_delay in net.true_link_delays_ms.items():
            self.assertAlmostEqual(result.estimated_link_delays_ms[edge], true_delay, places=6)

        report = self._run_or_skip(
            lambda: output.format_probing_report(
                net.topology, plan, measurements, result, ground_truth=net
            )
        )
        self.assertIn("Packet 1", report)
        self.assertIn("ONOS ->", report)
        self.assertIn("RTT1", report)
        self.assertIn("link_delay(", report)


if __name__ == "__main__":
    unittest.main()
