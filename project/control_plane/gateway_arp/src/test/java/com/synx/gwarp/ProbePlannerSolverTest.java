package com.synx.gwarp;

import com.synx.gwarp.ProbeService.DelaySolveOutput;
import com.synx.gwarp.ProbeService.Edge;
import com.synx.gwarp.ProbeService.ProbeCampaignResult;
import com.synx.gwarp.ProbeService.ProbeMeasurement;
import com.synx.gwarp.ProbeService.ProbePacketPlan;
import org.junit.Test;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Random;
import java.util.Set;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

/**
 * 控制平面主动发包规划、路径差值法解算与报告/JSON 序列化的 JUnit 4 单元测试。
 */
public class ProbePlannerSolverTest {

    @Test
    public void testNaturalDpidAndAliasOrdering() {
        List<String> raw = new ArrayList<>(List.of(
                "of:000000000000000a",
                "of:0000000000000002",
                "of:0000000000000001",
                "of:000000000000000f",
                "of:0000000000000003"
        ));
        raw.sort(ProbePlannerSolver::compareSwitchId);
        assertEquals(
                List.of(
                        "of:0000000000000001",
                        "of:0000000000000002",
                        "of:0000000000000003",
                        "of:000000000000000a",
                        "of:000000000000000f"
                ),
                raw
        );
        assertEquals("S10", ProbePlannerSolver.toAlias("of:000000000000000a"));
        assertEquals("S15", ProbePlannerSolver.toAlias("of:000000000000000f"));

        Edge norm = ProbePlannerSolver.normalizeEdge(
                "of:000000000000000a", "of:0000000000000002", 11, 7, null
        );
        assertEquals("of:0000000000000002", norm.u);
        assertEquals("of:000000000000000a", norm.v);
        assertEquals("S2", norm.uAlias);
        assertEquals("S10", norm.vAlias);
        assertEquals(7, norm.portOf(norm.u));
        assertEquals(11, norm.portOf(norm.v));
    }

    @Test
    public void testFifteenSwitchRandomTopologyCoverageZeroNoiseAccuracy() {
        int n = 15;
        Random rng = new Random(2026L);
        List<String> switches = new ArrayList<>();
        Map<String, String> aliasMap = new LinkedHashMap<>();
        for (int i = 1; i <= n; i++) {
            String dpid = String.format("of:%016x", i);
            switches.add(dpid);
            aliasMap.put(dpid, "S" + i);
        }

        // 随机生成树 + 随机补边（与甲的 generate_random_network 一致）
        List<String> shuffled = new ArrayList<>(switches);
        Collections.shuffle(shuffled, rng);
        long port = 10;
        Set<Edge> edgeSet = new HashSet<>();
        for (int i = 1; i < n; i++) {
            String u = shuffled.get(rng.nextInt(i));
            String v = shuffled.get(i);
            edgeSet.add(ProbePlannerSolver.normalizeEdge(u, v, port++, port++, aliasMap));
        }
        for (int i = 0; i < n; i++) {
            for (int j = i + 1; j < n; j++) {
                Edge cand = ProbePlannerSolver.normalizeEdge(switches.get(i), switches.get(j), port++, port++, aliasMap);
                if (!edgeSet.contains(cand) && rng.nextDouble() < 0.18) {
                    edgeSet.add(cand);
                }
            }
        }

        List<Edge> edges = new ArrayList<>(edgeSet);
        Collections.sort(edges);
        assertTrue("Expected loops in 15-node graph", edges.size() >= n + 1);

        Map<String, Map<String, Edge>> adjacency = ProbePlannerSolver.buildAdjacency(switches, edges);
        String sc = switches.get(rng.nextInt(switches.size()));
        List<ProbePacketPlan> plan = ProbePlannerSolver.planProbingPaths(
                switches, edges, adjacency, sc, aliasMap
        );
        assertEquals(edges.size() + 1, plan.size());
        assertEquals(ProbePlannerSolver.CAT_CALIBRATION, plan.get(0).category);

        double trueCtrl = 1.75;
        Map<Edge, Double> trueDelays = new HashMap<>();
        for (Edge e : edges) {
            trueDelays.put(e, 1.0 + Math.round(rng.nextDouble() * 19000.0) / 1000.0);
        }

        List<ProbeMeasurement> measurements = new ArrayList<>();
        for (ProbePacketPlan pkt : plan) {
            assertEquals("ONOS", pkt.devicePath.get(0));
            assertEquals("ONOS", pkt.devicePath.get(pkt.devicePath.size() - 1));
            assertEquals(sc, pkt.devicePath.get(1));
            assertEquals(sc, pkt.devicePath.get(pkt.devicePath.size() - 2));

            double rtt = 2.0 * trueCtrl;
            for (int h = 1; h <= pkt.devicePath.size() - 3; h++) {
                Edge hop = adjacency.get(pkt.devicePath.get(h)).get(pkt.devicePath.get(h + 1));
                rtt += trueDelays.get(hop);
            }
            measurements.add(new ProbeMeasurement(
                    pkt.packetId, pkt.displayPath, rtt, List.of(rtt)
            ));
        }

        DelaySolveOutput solved = ProbePlannerSolver.solveLinkDelays(
                edges, plan, measurements, aliasMap
        );
        assertEquals(new HashSet<>(edges), solved.estimatedLinkDelaysMs.keySet());
        try {
            ProbePlannerSolver.solveLinkDelays(edges, plan.subList(0, plan.size() - 1), measurements, aliasMap);
            org.junit.Assert.fail("Expected incomplete coverage to fail");
        } catch (IllegalStateException ex) {
            assertTrue(ex.getMessage().contains("missing links"));
        }
        assertEquals(trueCtrl, solved.estimatedCtrlDelayMs, 1e-6);
        for (Edge e : edges) {
            assertEquals(trueDelays.get(e), solved.estimatedLinkDelaysMs.get(e), 1e-6);
        }

        // 校验真实端口 brainGraph 构建与三段式报告输出
        for (Edge edge : edges) {
            org.junit.Assert.assertSame(edge, adjacency.get(edge.u).get(edge.v));
            org.junit.Assert.assertSame(edge, adjacency.get(edge.v).get(edge.u));
        }

        String report = ProbePlannerSolver.formatProbingReport(
                switches, aliasMap, edges, sc, 2026, 3, plan, measurements, solved
        );
        assertTrue(report.contains("Packet 1"));
        assertTrue(report.contains("ONOS ->"));
        assertTrue(report.contains("RTT1 ="));
        assertTrue(report.contains("link_delay("));

        ProbeCampaignResult campaign = new ProbeCampaignResult(
                1000L, 45L, sc, aliasMap.get(sc), 2026, 3,
                switches, aliasMap, edges, plan.size(), plan, measurements,
                solved.estimatedCtrlDelayMs, solved.estimatedLinkDelaysMs,
                adjacency, report
        );
        String json = ProbePlannerSolver.toJson(campaign);
        assertTrue(json.contains("\"ok\":true"));
        assertTrue(json.contains("\"brainGraph\":{"));
        for (Edge edge : edges) {
            String weight = String.format(Locale.ROOT, ",\"weight\":%.4f}", trueDelays.get(edge));
            assertTrue(json.contains("\"" + edge.v + "\":{\"sport\":" + edge.uPort
                    + ",\"dport\":" + edge.vPort + weight));
            assertTrue(json.contains("\"" + edge.u + "\":{\"sport\":" + edge.vPort
                    + ",\"dport\":" + edge.uPort + weight));
        }
        assertTrue(json.contains("\"estimatedLinkDelaysMs\":{"));
    }
}
