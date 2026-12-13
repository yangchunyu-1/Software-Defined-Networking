package com.synx.gwarp;

import com.synx.gwarp.ProbeService.BrainEdge;
import com.synx.gwarp.ProbeService.DelaySolveOutput;
import com.synx.gwarp.ProbeService.EdgeKey;
import com.synx.gwarp.ProbeService.ProbeCampaignResult;
import com.synx.gwarp.ProbeService.ProbeMeasurement;
import com.synx.gwarp.ProbeService.ProbePacketPlan;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Deque;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * 纯 Java 11 主动发包规划器、法方程最小二乘解算器与三段式报告生成器。
 *
 * <p>算法与 {@code probing_sim/planner.py}、{@code probing_sim/solver.py}、
 * {@code probing_sim/output.py} 完全同构，且不依赖任何 ONOS 运行时容器对象，
 * 既可在 OSGi 插件内在线运行，也可通过 JUnit 离线精确验收。</p>
 */
public final class ProbePlannerSolver {

    public static final String CONTROL_NODE = "ONOS";
    public static final String CAT_CALIBRATION = "control_calibration";
    public static final String CAT_TREE = "tree_branch";
    public static final String CAT_CYCLE = "fundamental_cycle";

    private static final double DEFAULT_TOL = 1e-9;
    private static final double MIN_BRAIN_WEIGHT_MS = 0.01;
    private static final Pattern FLAT_JSON_KV = Pattern.compile(
            "\"([^\"]+)\"\\s*:\\s*(\"([^\"]*)\"|(-?\\d+(?:\\.\\d+)?)|true|false|null)"
    );

    private ProbePlannerSolver() {
    }

    /**
     * 解析交换机自然排序序号：同时支持 "S10" 与 "of:000000000000000a"（均解析为 10）。
     */
    public static long parseSwitchNumericOrder(String switchId) {
        if (switchId == null) {
            return Long.MAX_VALUE;
        }
        String s = switchId.trim();
        if (s.length() >= 2 && (s.charAt(0) == 'S' || s.charAt(0) == 's')) {
            String digits = s.substring(1);
            if (digits.chars().allMatch(Character::isDigit)) {
                try {
                    return Long.parseLong(digits);
                } catch (NumberFormatException ignored) {
                    return Long.MAX_VALUE;
                }
            }
        }
        if (s.startsWith("of:") && s.length() > 3) {
            String hex = s.substring(3);
            try {
                return Long.parseUnsignedLong(hex, 16);
            } catch (NumberFormatException ignored) {
                return Long.MAX_VALUE;
            }
        }
        return Long.MAX_VALUE;
    }

    /**
     * 自然序比较两个交换机 ID，确保 S2 / of:...02 严格排在 S10 / of:...0a 前面。
     */
    public static int compareSwitchId(String a, String b) {
        long oa = parseSwitchNumericOrder(a);
        long ob = parseSwitchNumericOrder(b);
        if (oa != ob) {
            return Long.compare(oa, ob);
        }
        String sa = a == null ? "" : a;
        String sb = b == null ? "" : b;
        return sa.compareTo(sb);
    }

    /**
     * 将 ONOS DeviceId（如 "of:000000000000000a"）转换为可读别名（如 "S10"）。
     */
    public static String toAlias(String deviceId) {
        if (deviceId == null) {
            return "";
        }
        String trimmed = deviceId.trim();
        if (trimmed.length() >= 2 && (trimmed.charAt(0) == 'S' || trimmed.charAt(0) == 's')
                && trimmed.substring(1).chars().allMatch(Character::isDigit)) {
            return "S" + trimmed.substring(1);
        }
        long num = parseSwitchNumericOrder(trimmed);
        if (num != Long.MAX_VALUE && num >= 0) {
            return "S" + num;
        }
        return trimmed;
    }

    /**
     * 归一化无向链路端点并拒绝自环。
     */
    public static EdgeKey normalizeEdge(String u, String v, Map<String, String> aliasMap) {
        if (u == null || v == null || u.trim().isEmpty() || v.trim().isEmpty()) {
            throw new IllegalArgumentException("Edge endpoints must be non-empty");
        }
        String left = u.trim();
        String right = v.trim();
        if (left.equals(right)) {
            throw new IllegalArgumentException("Self-loop edge is not allowed: " + left);
        }
        if (compareSwitchId(left, right) <= 0) {
            return new EdgeKey(
                    left,
                    right,
                    resolveAlias(left, aliasMap),
                    resolveAlias(right, aliasMap)
            );
        }
        return new EdgeKey(
                right,
                left,
                resolveAlias(right, aliasMap),
                resolveAlias(left, aliasMap)
        );
    }

    private static String resolveAlias(String dev, Map<String, String> aliasMap) {
        if (aliasMap != null && aliasMap.containsKey(dev)) {
            return aliasMap.get(dev);
        }
        return toAlias(dev);
    }

    /**
     * 基于 BFS 生成树 + 基本环路规划 K = M + 1 个满秩主动探测包。
     */
    public static List<ProbePacketPlan> planProbingPaths(
            List<String> switches,
            List<EdgeKey> edges,
            Map<String, List<String>> adjacency,
            String controllerSwitch,
            Map<String, String> deviceToAlias
    ) {
        if (switches == null || switches.isEmpty()) {
            throw new IllegalArgumentException("Topology switches cannot be empty");
        }
        if (!switches.contains(controllerSwitch)) {
            throw new IllegalArgumentException("Controller switch not in topology: " + controllerSwitch);
        }

        List<EdgeKey> orderedEdges = new ArrayList<>(edges);
        Collections.sort(orderedEdges);

        Map<String, String> parentMap = new LinkedHashMap<>();
        List<String> bfsOrder = new ArrayList<>();
        List<EdgeKey> treeEdges = new ArrayList<>();
        Set<EdgeKey> treeEdgeSet = new HashSet<>();

        Deque<String> queue = new ArrayDeque<>();
        parentMap.put(controllerSwitch, null);
        bfsOrder.add(controllerSwitch);
        queue.add(controllerSwitch);

        while (!queue.isEmpty()) {
            String cur = queue.poll();
            List<String> neighbors = new ArrayList<>(
                    adjacency.getOrDefault(cur, Collections.emptyList())
            );
            neighbors.sort(ProbePlannerSolver::compareSwitchId);
            for (String nxt : neighbors) {
                if (!parentMap.containsKey(nxt)) {
                    parentMap.put(nxt, cur);
                    bfsOrder.add(nxt);
                    EdgeKey te = normalizeEdge(cur, nxt, deviceToAlias);
                    treeEdges.add(te);
                    treeEdgeSet.add(te);
                    queue.add(nxt);
                }
            }
        }

        if (bfsOrder.size() != switches.size()) {
            throw new IllegalStateException(
                    "Active topology is disconnected: reached " + bfsOrder.size()
                            + " of " + switches.size() + " switches from " + controllerSwitch
            );
        }

        List<EdgeKey> chordEdges = new ArrayList<>();
        for (EdgeKey e : orderedEdges) {
            if (!treeEdgeSet.contains(e)) {
                chordEdges.add(e);
            }
        }

        List<ProbePacketPlan> packets = new ArrayList<>(orderedEdges.size() + 1);
        int nextId = 1;

        // Packet 1: ONOS -> Sc -> ONOS（控制信道往返标定包）
        List<String> calibDevPath = List.of(CONTROL_NODE, controllerSwitch, CONTROL_NODE);
        List<String> calibDispPath = toDisplayPath(calibDevPath, deviceToAlias);
        packets.add(new ProbePacketPlan(nextId++, CAT_CALIBRATION, null, calibDevPath, calibDispPath));

        // Packet 2 .. N: BFS 树边往返包
        for (int i = 1; i < bfsOrder.size(); i++) {
            String target = bfsOrder.get(i);
            List<String> treePath = traceTreePath(parentMap, controllerSwitch, target);
            List<String> fullDevPath = new ArrayList<>(treePath.size() * 2 + 1);
            fullDevPath.add(CONTROL_NODE);
            fullDevPath.addAll(treePath);
            for (int k = treePath.size() - 2; k >= 0; k--) {
                fullDevPath.add(treePath.get(k));
            }
            fullDevPath.add(CONTROL_NODE);

            EdgeKey unlocked = normalizeEdge(parentMap.get(target), target, deviceToAlias);
            packets.add(new ProbePacketPlan(
                    nextId++,
                    CAT_TREE,
                    unlocked,
                    fullDevPath,
                    toDisplayPath(fullDevPath, deviceToAlias)
            ));
        }

        // Packet N+1 .. M+1: 非树边基本环路包
        for (EdgeKey chord : chordEdges) {
            List<String> pathU = traceTreePath(parentMap, controllerSwitch, chord.u);
            List<String> pathV = traceTreePath(parentMap, controllerSwitch, chord.v);
            List<String> fullDevPath = new ArrayList<>(pathU.size() + pathV.size() + 2);
            fullDevPath.add(CONTROL_NODE);
            fullDevPath.addAll(pathU);
            for (int k = pathV.size() - 1; k >= 0; k--) {
                fullDevPath.add(pathV.get(k));
            }
            fullDevPath.add(CONTROL_NODE);

            packets.add(new ProbePacketPlan(
                    nextId++,
                    CAT_CYCLE,
                    chord,
                    fullDevPath,
                    toDisplayPath(fullDevPath, deviceToAlias)
            ));
        }

        return packets;
    }

    public static List<String> traceTreePath(
            Map<String, String> parentMap,
            String root,
            String target
    ) {
        if (!parentMap.containsKey(target)) {
            throw new IllegalArgumentException("Target not in spanning tree: " + target);
        }
        List<String> rev = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        String cur = target;
        while (cur != null) {
            if (!seen.add(cur)) {
                throw new IllegalStateException("Cycle detected in parentMap at " + cur);
            }
            rev.add(cur);
            if (cur.equals(root)) {
                Collections.reverse(rev);
                return rev;
            }
            cur = parentMap.get(cur);
        }
        throw new IllegalArgumentException("Root " + root + " could not be reached from " + target);
    }

    private static List<String> toDisplayPath(List<String> devPath, Map<String, String> aliasMap) {
        List<String> disp = new ArrayList<>(devPath.size());
        for (String node : devPath) {
            if (CONTROL_NODE.equals(node)) {
                disp.add(CONTROL_NODE);
            } else {
                disp.add(resolveAlias(node, aliasMap));
            }
        }
        return disp;
    }

    /**
     * 构造线性方程组 A * x = r 并用法方程 (A^T A) x = A^T r + 列主元高斯消元法解算全网单跳时延。
     */
    public static DelaySolveOutput solveLinkDelays(
            List<EdgeKey> edges,
            List<ProbePacketPlan> packets,
            List<ProbeMeasurement> measurements,
            Map<String, String> deviceToAlias
    ) {
        List<EdgeKey> orderedEdges = new ArrayList<>(edges);
        Collections.sort(orderedEdges);

        int numUnknowns = orderedEdges.size() + 1;
        Map<EdgeKey, Integer> edgeToCol = new HashMap<>();
        for (int idx = 0; idx < orderedEdges.size(); idx++) {
            edgeToCol.put(orderedEdges.get(idx), idx + 1);
        }

        Map<Integer, ProbeMeasurement> measById = new HashMap<>();
        for (ProbeMeasurement m : measurements) {
            if (measById.put(m.packetId, m) != null) {
                throw new IllegalArgumentException("Duplicate measurement for packetId=" + m.packetId);
            }
        }

        int numRows = packets.size();
        if (numRows < numUnknowns) {
            throw new IllegalArgumentException(
                    "Underdetermined probe system: rows=" + numRows + " < unknowns=" + numUnknowns
            );
        }

        double[][] matrixA = new double[numRows][numUnknowns];
        double[] vectorR = new double[numRows];

        for (int rowIdx = 0; rowIdx < numRows; rowIdx++) {
            ProbePacketPlan pkt = packets.get(rowIdx);
            ProbeMeasurement meas = measById.get(pkt.packetId);
            if (meas == null) {
                throw new IllegalArgumentException("Missing RTT measurement for Packet " + pkt.packetId);
            }
            matrixA[rowIdx][0] = 2.0;
            List<String> path = pkt.devicePath;
            for (int hop = 1; hop <= path.size() - 3; hop++) {
                EdgeKey edge = normalizeEdge(path.get(hop), path.get(hop + 1), deviceToAlias);
                Integer col = edgeToCol.get(edge);
                if (col == null) {
                    throw new IllegalArgumentException("Unknown edge in probe path: " + edge);
                }
                matrixA[rowIdx][col] += 1.0;
            }
            vectorR[rowIdx] = meas.rttMs;
        }

        // 法方程 G = A^T A, b = A^T r
        double[][] g = new double[numUnknowns][numUnknowns];
        double[] b = new double[numUnknowns];
        for (int i = 0; i < numUnknowns; i++) {
            for (int k = 0; k < numRows; k++) {
                double aik = matrixA[k][i];
                if (aik == 0.0) {
                    continue;
                }
                b[i] += aik * vectorR[k];
                for (int j = i; j < numUnknowns; j++) {
                    g[i][j] += aik * matrixA[k][j];
                }
            }
            for (int j = 0; j < i; j++) {
                g[i][j] = g[j][i];
            }
        }

        // 部分主元（列主元）高斯消元
        int rank = 0;
        for (int col = 0; col < numUnknowns; col++) {
            int pivotRow = col;
            double maxAbs = Math.abs(g[col][col]);
            for (int row = col + 1; row < numUnknowns; row++) {
                double candidate = Math.abs(g[row][col]);
                if (candidate > maxAbs) {
                    maxAbs = candidate;
                    pivotRow = row;
                }
            }
            if (maxAbs <= DEFAULT_TOL) {
                continue;
            }
            rank++;
            if (pivotRow != col) {
                double[] tmpRow = g[col];
                g[col] = g[pivotRow];
                g[pivotRow] = tmpRow;
                double tmpB = b[col];
                b[col] = b[pivotRow];
                b[pivotRow] = tmpB;
            }
            double pivotVal = g[col][col];
            for (int row = col + 1; row < numUnknowns; row++) {
                double factor = g[row][col] / pivotVal;
                if (factor == 0.0) {
                    continue;
                }
                for (int c = col; c < numUnknowns; c++) {
                    g[row][c] -= factor * g[col][c];
                }
                b[row] -= factor * b[col];
            }
        }

        if (rank < numUnknowns) {
            throw new IllegalStateException(
                    "Probe matrix is rank-deficient: rank=" + rank + " < unknowns=" + numUnknowns
            );
        }

        double[] x = new double[numUnknowns];
        for (int row = numUnknowns - 1; row >= 0; row--) {
            double sum = 0.0;
            for (int col = row + 1; col < numUnknowns; col++) {
                sum += g[row][col] * x[col];
            }
            x[row] = (b[row] - sum) / g[row][row];
        }

        double maxResidual = 0.0;
        for (int k = 0; k < numRows; k++) {
            double pred = 0.0;
            for (int c = 0; c < numUnknowns; c++) {
                pred += matrixA[k][c] * x[c];
            }
            maxResidual = Math.max(maxResidual, Math.abs(pred - vectorR[k]));
        }

        Map<EdgeKey, Double> linkDelays = new LinkedHashMap<>();
        for (int idx = 0; idx < orderedEdges.size(); idx++) {
            linkDelays.put(orderedEdges.get(idx), x[idx + 1]);
        }

        return new DelaySolveOutput(x[0], linkDelays, rank, numUnknowns, maxResidual);
    }

    /**
     * 计算多轮 RTT 采样的中位数（抗 JVM GC 与内核调度单次毛刺）。
     */
    public static double median(List<Double> values) {
        if (values == null || values.isEmpty()) {
            throw new IllegalArgumentException("Cannot compute median of empty list");
        }
        List<Double> copy = new ArrayList<>(values);
        Collections.sort(copy);
        int n = copy.size();
        if (n % 2 == 1) {
            return copy.get(n / 2);
        }
        return 0.5 * (copy.get(n / 2 - 1) + copy.get(n / 2));
    }

    /**
     * 构建兼容应用平面 {@code brain/} 的真实端口带权图（权重带非负下界保护，直接兼容 Dijkstra + flow.py）。
     */
    public static Map<String, Map<String, BrainEdge>> buildBrainWeightedGraph(
            List<String> switches,
            Map<String, Map<String, long[]>> directedPorts,
            Map<EdgeKey, Double> estimatedLinkDelaysMs,
            Map<String, String> deviceToAlias
    ) {
        Map<String, Map<String, BrainEdge>> graph = new LinkedHashMap<>();
        for (String sw : switches) {
            graph.put(sw, new LinkedHashMap<>());
        }
        for (Map.Entry<String, Map<String, long[]>> entry : directedPorts.entrySet()) {
            String u = entry.getKey();
            Map<String, BrainEdge> outMap = graph.computeIfAbsent(u, k -> new LinkedHashMap<>());
            for (Map.Entry<String, long[]> nbrEntry : entry.getValue().entrySet()) {
                String v = nbrEntry.getKey();
                long[] spDp = nbrEntry.getValue();
                EdgeKey ek = normalizeEdge(u, v, deviceToAlias);
                double rawDelay = estimatedLinkDelaysMs.getOrDefault(ek, 1.0);
                double safeWeight = Math.max(MIN_BRAIN_WEIGHT_MS, rawDelay);
                outMap.put(v, new BrainEdge(spDp[0], spDp[1], safeWeight));
            }
        }
        return graph;
    }

    /**
     * 生成与 {@code probing_sim/output.py} 完全对齐的答辩三段式规范终端报告。
     */
    public static String formatProbingReport(
            List<String> switches,
            Map<String, String> deviceToAlias,
            List<EdgeKey> edges,
            String controllerSwitchDevice,
            Integer seed,
            int rounds,
            List<ProbePacketPlan> packets,
            List<ProbeMeasurement> measurements,
            DelaySolveOutput solveOutput
    ) {
        String scAlias = resolveAlias(controllerSwitchDevice, deviceToAlias);
        String sepMajor = "=".repeat(78);
        String sepMinor = "-".repeat(78);

        String switchSpan = switches.isEmpty()
                ? "0 台"
                : String.format(
                        Locale.ROOT,
                        "%d 台 (%s ~ %s)",
                        switches.size(),
                        resolveAlias(switches.get(0), deviceToAlias),
                        resolveAlias(switches.get(switches.size() - 1), deviceToAlias)
                );
        String seedDesc = seed == null ? "None (动态随机选择 Sc)" : String.valueOf(seed);

        long calibCount = packets.stream().filter(p -> CAT_CALIBRATION.equals(p.category)).count();
        long treeCount = packets.stream().filter(p -> CAT_TREE.equals(p.category)).count();
        long cycleCount = packets.stream().filter(p -> CAT_CYCLE.equals(p.category)).count();

        Map<Integer, ProbeMeasurement> measById = new HashMap<>();
        for (ProbeMeasurement m : measurements) {
            measById.put(m.packetId, m);
        }

        StringBuilder sb = new StringBuilder(2048);
        sb.append(sepMajor).append('\n');
        sb.append("ONOS 控制平面插件 (com.synx.gwarp) 真机主动发包链路时延测量报告\n");
        sb.append(sepMajor).append('\n');
        sb.append("【拓扑概览】\n");
        sb.append("  在线交换机规模    : ").append(switchSpan).append('\n');
        sb.append("  无向物理链路总数  : M = ").append(edges.size()).append(" 条\n");
        sb.append("  ONOS 单点探测接入 : Sc = ").append(scAlias)
                .append(" (").append(controllerSwitchDevice).append(")\n");
        sb.append("  采样轮数 / 种子   : rounds = ").append(rounds)
                .append(" (中位数滤波) | seed = ").append(seedDesc).append("\n\n");

        sb.append(sepMinor).append('\n');
        sb.append("【输出一：发包总数与编号】\n");
        sb.append(String.format(
                Locale.ROOT,
                "  主动探测发包总数  : K = %d 个 (标定包 %d + 树边包 %d + 环路包 %d)%n",
                packets.size(), calibCount, treeCount, cycleCount
        ));
        for (ProbePacketPlan pkt : packets) {
            String label = categoryLabel(pkt.category);
            String targetDesc = pkt.targetEdge == null
                    ? CONTROL_NODE + " <-> " + scAlias
                    : pkt.targetEdge.aliasPair();
            sb.append(String.format(
                    Locale.ROOT,
                    "  Packet %d: [%s] 目标 = %s%n",
                    pkt.packetId, label, targetDesc
            ));
        }
        sb.append('\n');

        sb.append(sepMinor).append('\n');
        sb.append("【输出二：每条探测路径与实测 RTT】\n");
        for (ProbePacketPlan pkt : packets) {
            ProbeMeasurement meas = measById.get(pkt.packetId);
            String pathStr = String.join(" -> ", pkt.displayPath);
            sb.append(String.format(
                    Locale.ROOT,
                    "  Packet %d: %s    RTT%d = %.3f ms%n",
                    pkt.packetId, pathStr, pkt.packetId, meas.rttMs
            ));
        }
        sb.append('\n');

        sb.append(sepMinor).append('\n');
        sb.append("【输出三：全网单条链路时延解算结果】\n");
        String rankState = solveOutput.matrixRank == solveOutput.numUnknowns ? "满秩唯一可解" : "秩亏";
        sb.append(String.format(
                Locale.ROOT,
                "  方程组满秩校验    : rank = %d / %d (%s)%n",
                solveOutput.matrixRank, solveOutput.numUnknowns, rankState
        ));
        sb.append(String.format(
                Locale.ROOT,
                "  最大方程残差      : max_residual = %.6f ms%n",
                solveOutput.maxResidualMs
        ));
        sb.append(String.format(
                Locale.ROOT,
                "  ctrl_delay(%s, %s) = %.3f ms%n%n",
                CONTROL_NODE, scAlias, solveOutput.estimatedCtrlDelayMs
        ));

        for (EdgeKey edge : edges) {
            double val = solveOutput.estimatedLinkDelaysMs.get(edge);
            sb.append(String.format(
                    Locale.ROOT,
                    "  link_delay(%s, %s) = %.3f ms    [%s <-> %s]%n",
                    edge.uAlias, edge.vAlias, val, edge.u, edge.v
            ));
        }
        sb.append(sepMajor);
        return sb.toString();
    }

    private static String categoryLabel(String category) {
        if (CAT_CALIBRATION.equals(category)) {
            return "控制信道标定包";
        }
        if (CAT_TREE.equals(category)) {
            return "BFS 树边往返包";
        }
        if (CAT_CYCLE.equals(category)) {
            return "非树边基本环路包";
        }
        return category;
    }

    /**
     * 轻量平坦 JSON 解析（供 REST POST /probe/run 读取可选参数，零第三方依赖）。
     */
    public static Map<String, String> parseFlatJson(String body) {
        Map<String, String> map = new HashMap<>();
        if (body == null || body.trim().isEmpty()) {
            return map;
        }
        Matcher m = FLAT_JSON_KV.matcher(body);
        while (m.find()) {
            String key = m.group(1);
            String strVal = m.group(3);
            String rawVal = m.group(2);
            if (strVal != null) {
                map.put(key, strVal);
            } else if (!"null".equals(rawVal)) {
                map.put(key, rawVal);
            }
        }
        return map;
    }

    /**
     * 将 {@link ProbeCampaignResult} 序列化为标准 JSON 字符串（零 Jackson 版本耦合风险）。
     */
    public static String toJson(ProbeCampaignResult r) {
        StringBuilder sb = new StringBuilder(4096);
        sb.append('{');
        sb.append("\"ok\":true,");
        sb.append("\"timestampMs\":").append(r.timestampMs).append(',');
        sb.append("\"durationMs\":").append(r.durationMs).append(',');
        sb.append("\"controllerSwitch\":").append(jsonStr(r.controllerSwitchDevice)).append(',');
        sb.append("\"controllerSwitchAlias\":").append(jsonStr(r.controllerSwitchAlias)).append(',');
        sb.append("\"seed\":").append(r.seed == null ? "null" : r.seed).append(',');
        sb.append("\"rounds\":").append(r.rounds).append(',');
        sb.append("\"numSwitches\":").append(r.switches.size()).append(',');
        sb.append("\"numLinks\":").append(r.edges.size()).append(',');
        sb.append("\"totalPackets\":").append(r.totalPackets).append(',');
        sb.append("\"matrixRank\":").append(r.matrixRank).append(',');
        sb.append("\"numUnknowns\":").append(r.numUnknowns).append(',');
        sb.append("\"maxResidualMs\":").append(fmtNum(r.maxResidualMs, 6)).append(',');
        sb.append("\"estimatedCtrlDelayMs\":").append(fmtNum(r.estimatedCtrlDelayMs, 4)).append(',');

        // switches & deviceToAlias
        sb.append("\"switches\":[");
        for (int i = 0; i < r.switches.size(); i++) {
            if (i > 0) {
                sb.append(',');
            }
            sb.append(jsonStr(r.switches.get(i)));
        }
        sb.append("],");

        sb.append("\"deviceToAlias\":{");
        int idx = 0;
        for (Map.Entry<String, String> e : r.deviceToAlias.entrySet()) {
            if (idx++ > 0) {
                sb.append(',');
            }
            sb.append(jsonStr(e.getKey())).append(':').append(jsonStr(e.getValue()));
        }
        sb.append("},");

        // estimatedLinkDelaysMs (alias keys like "S1-S2") & estimatedDeviceLinkDelaysMs
        sb.append("\"estimatedLinkDelaysMs\":{");
        idx = 0;
        for (Map.Entry<EdgeKey, Double> e : r.estimatedLinkDelaysMs.entrySet()) {
            if (idx++ > 0) {
                sb.append(',');
            }
            sb.append(jsonStr(e.getKey().aliasKey())).append(':').append(fmtNum(e.getValue(), 4));
        }
        sb.append("},");

        sb.append("\"estimatedDeviceLinkDelaysMs\":{");
        idx = 0;
        for (Map.Entry<EdgeKey, Double> e : r.estimatedLinkDelaysMs.entrySet()) {
            if (idx++ > 0) {
                sb.append(',');
            }
            sb.append(jsonStr(e.getKey().deviceKey())).append(':').append(fmtNum(e.getValue(), 4));
        }
        sb.append("},");

        // measurements
        Map<Integer, ProbePacketPlan> planById = new HashMap<>();
        for (ProbePacketPlan p : r.packets) {
            planById.put(p.packetId, p);
        }
        sb.append("\"measurements\":[");
        for (int i = 0; i < r.measurements.size(); i++) {
            if (i > 0) {
                sb.append(',');
            }
            ProbeMeasurement m = r.measurements.get(i);
            ProbePacketPlan p = planById.get(m.packetId);
            sb.append('{');
            sb.append("\"packetId\":").append(m.packetId).append(',');
            sb.append("\"category\":").append(jsonStr(p != null ? p.category : "")).append(',');
            sb.append("\"targetEdge\":").append(
                    p != null && p.targetEdge != null ? jsonStr(p.targetEdge.aliasKey()) : "null"
            ).append(',');
            sb.append("\"path\":[");
            for (int k = 0; k < m.displayPath.size(); k++) {
                if (k > 0) {
                    sb.append(',');
                }
                sb.append(jsonStr(m.displayPath.get(k)));
            }
            sb.append("],");
            sb.append("\"rttMs\":").append(fmtNum(m.rttMs, 4)).append(',');
            sb.append("\"roundSamplesMs\":[");
            for (int k = 0; k < m.roundSamplesMs.size(); k++) {
                if (k > 0) {
                    sb.append(',');
                }
                sb.append(fmtNum(m.roundSamplesMs.get(k), 4));
            }
            sb.append("]}");
        }
        sb.append("],");

        // brainGraph (directly compatible with brain/topo.py, brain/path.py, brain/flow.py!)
        sb.append("\"brainGraph\":{");
        int uIdx = 0;
        for (Map.Entry<String, Map<String, BrainEdge>> uEntry : r.brainGraph.entrySet()) {
            if (uIdx++ > 0) {
                sb.append(',');
            }
            sb.append(jsonStr(uEntry.getKey())).append(":{");
            int vIdx = 0;
            for (Map.Entry<String, BrainEdge> vEntry : uEntry.getValue().entrySet()) {
                if (vIdx++ > 0) {
                    sb.append(',');
                }
                BrainEdge be = vEntry.getValue();
                sb.append(jsonStr(vEntry.getKey())).append(":{")
                        .append("\"sport\":").append(be.sport).append(',')
                        .append("\"dport\":").append(be.dport).append(',')
                        .append("\"weight\":").append(fmtNum(be.weight, 4))
                        .append('}');
            }
            sb.append('}');
        }
        sb.append("},");

        sb.append("\"report\":").append(jsonStr(r.formattedReport));
        sb.append('}');
        return sb.toString();
    }

    public static String statusToJson(Map<String, Object> status) {
        StringBuilder sb = new StringBuilder(256);
        sb.append('{');
        int i = 0;
        for (Map.Entry<String, Object> e : status.entrySet()) {
            if (i++ > 0) {
                sb.append(',');
            }
            sb.append(jsonStr(e.getKey())).append(':');
            Object val = e.getValue();
            if (val == null) {
                sb.append("null");
            } else if (val instanceof Number || val instanceof Boolean) {
                sb.append(val);
            } else {
                sb.append(jsonStr(String.valueOf(val)));
            }
        }
        sb.append('}');
        return sb.toString();
    }

    public static String errorToJson(String error, String detail) {
        return "{\"ok\":false,\"error\":" + jsonStr(error)
                + ",\"detail\":" + jsonStr(detail == null ? "" : detail) + "}";
    }

    private static String fmtNum(double val, int decimals) {
        if (Double.isNaN(val) || Double.isInfinite(val)) {
            return "0.0";
        }
        return String.format(Locale.ROOT, "%." + decimals + "f", val);
    }

    public static String jsonStr(String s) {
        if (s == null) {
            return "null";
        }
        StringBuilder sb = new StringBuilder(s.length() + 16);
        sb.append('"');
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '"':
                    sb.append("\\\"");
                    break;
                case '\\':
                    sb.append("\\\\");
                    break;
                case '\n':
                    sb.append("\\n");
                    break;
                case '\r':
                    sb.append("\\r");
                    break;
                case '\t':
                    sb.append("\\t");
                    break;
                default:
                    if (c < 0x20) {
                        sb.append(String.format(Locale.ROOT, "\\u%04x", (int) c));
                    } else {
                        sb.append(c);
                    }
            }
        }
        sb.append('"');
        return sb.toString();
    }
}
