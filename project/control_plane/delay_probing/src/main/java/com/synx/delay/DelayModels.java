package com.synx.delay;

import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;

/**
 * 全组共享的冻结数据模型与键规范（与 Python 侧 probing_sim/models.py 1:1 对应，禁止随意修改）。
 *
 * <p>零外部依赖（纯 JDK 11），方便乙在离线环境下直接编译单测算法逻辑。
 */
public final class DelayModels {

    /** 探测路径首尾统一的控制器逻辑节点名。 */
    public static final String CONTROL_NODE = "ONOS";

    /** 自定义探测帧以太网类型（与 IPv4 0x0800、ARP 0x0806、LLDP 0x88cc 完全隔离）。 */
    public static final short PROBE_ETHERTYPE = (short) 0x88b5;

    private DelayModels() {
    }

    /** 返回交换机自然排序键，确保 "S2" 排在 "S10" 之前。 */
    public static int switchSortKey(String switchId) {
        if (switchId != null && switchId.length() > 1
                && (switchId.charAt(0) == 'S' || switchId.charAt(0) == 's')) {
            String digits = switchId.substring(1);
            boolean allDigits = true;
            for (int i = 0; i < digits.length(); i++) {
                if (!Character.isDigit(digits.charAt(i))) {
                    allDigits = false;
                    break;
                }
            }
            if (allDigits) {
                return Integer.parseInt(digits);
            }
        }
        return 1_000_000_000;
    }

    /** 将逻辑交换机名转换为 OpenFlow DPID（例如 "S15" -> "of:000000000000000f"）。 */
    public static String switchToDpid(String switchId) {
        if (switchId == null || switchId.trim().isEmpty()) {
            throw new IllegalArgumentException("Invalid switchId: " + switchId);
        }
        String text = switchId.trim();
        String low = text.toLowerCase(Locale.ROOT);
        if (low.startsWith("of:") && low.length() == 19) {
            Long.parseUnsignedLong(low.substring(3), 16);
            return low;
        }
        if (text.length() > 1 && (text.charAt(0) == 'S' || text.charAt(0) == 's')) {
            int num = Integer.parseInt(text.substring(1));
            if (num <= 0) {
                throw new IllegalArgumentException("Switch number must be positive: " + switchId);
            }
            return String.format("of:%016x", num);
        }
        throw new IllegalArgumentException("Cannot convert switchId to DPID: " + switchId);
    }

    /** 将 OpenFlow DPID 转换为逻辑交换机名（例如 "of:000000000000000f" -> "S15"）。 */
    public static String dpidToSwitch(String dpid) {
        if (dpid == null || dpid.trim().isEmpty()) {
            throw new IllegalArgumentException("Invalid dpid: " + dpid);
        }
        String text = dpid.trim();
        if (text.length() > 1 && (text.charAt(0) == 'S' || text.charAt(0) == 's')) {
            int num = Integer.parseInt(text.substring(1));
            if (num <= 0) {
                throw new IllegalArgumentException("Switch number must be positive: " + dpid);
            }
            return "S" + num;
        }
        String low = text.toLowerCase(Locale.ROOT);
        if (low.startsWith("of:") && low.length() == 19) {
            long num = Long.parseUnsignedLong(low.substring(3), 16);
            if (num <= 0) {
                throw new IllegalArgumentException("DPID numeric value must be positive: " + dpid);
            }
            return "S" + num;
        }
        throw new IllegalArgumentException("Cannot convert DPID to switchId: " + dpid);
    }

    /** 将一条无向链路的两个端点归一化为有序 EdgeKey，并拒绝自环。 */
    public static EdgeKey normalizeEdge(String u, String v) {
        String left = u == null ? "" : u.trim();
        String right = v == null ? "" : v.trim();
        if (left.isEmpty() || right.isEmpty()) {
            throw new IllegalArgumentException("Edge endpoints must be non-empty: (" + u + ", " + v + ")");
        }
        if (left.equals(right)) {
            throw new IllegalArgumentException("Self-loop edge is not allowed: " + left);
        }
        int cmp = compareSwitch(left, right);
        return cmp <= 0 ? new EdgeKey(left, right) : new EdgeKey(right, left);
    }

    public static int compareSwitch(String a, String b) {
        int c = Integer.compare(switchSortKey(a), switchSortKey(b));
        return c != 0 ? c : a.compareTo(b);
    }

    /** 归一化无向链路键。 */
    public static final class EdgeKey implements Comparable<EdgeKey> {
        public final String u;
        public final String v;

        public EdgeKey(String u, String v) {
            this.u = u;
            this.v = v;
        }

        public String asKeyString() {
            return u + "-" + v;
        }

        @Override
        public int compareTo(EdgeKey other) {
            int c = compareSwitch(this.u, other.u);
            return c != 0 ? c : compareSwitch(this.v, other.v);
        }

        @Override
        public boolean equals(Object o) {
            if (this == o) {
                return true;
            }
            if (!(o instanceof EdgeKey)) {
                return false;
            }
            EdgeKey that = (EdgeKey) o;
            return Objects.equals(u, that.u) && Objects.equals(v, that.v);
        }

        @Override
        public int hashCode() {
            return Objects.hash(u, v);
        }

        @Override
        public String toString() {
            return "(" + u + ", " + v + ")";
        }
    }

    /** 从 ONOS DeviceService / LinkService 采集到的实时拓扑快照。 */
    public static final class TopologySnapshot {
        public final List<String> switches;
        public final List<EdgeKey> edges;
        public final Map<String, List<String>> adjacency;
        public final String controllerSwitch;
        public final Map<String, String> dpidMap;
        /** 有向出端口表：键格式为 "u->v"，值为 u 连向 v 的真实 OVS 端口号。 */
        public final Map<String, Integer> portMap;

        public TopologySnapshot(List<String> switches,
                                List<EdgeKey> edges,
                                Map<String, List<String>> adjacency,
                                String controllerSwitch,
                                Map<String, String> dpidMap,
                                Map<String, Integer> portMap) {
            this.switches = Collections.unmodifiableList(new ArrayList<>(switches));
            this.edges = Collections.unmodifiableList(new ArrayList<>(edges));
            Map<String, List<String>> adjCopy = new LinkedHashMap<>();
            for (Map.Entry<String, List<String>> e : adjacency.entrySet()) {
                adjCopy.put(e.getKey(), Collections.unmodifiableList(new ArrayList<>(e.getValue())));
            }
            this.adjacency = Collections.unmodifiableMap(adjCopy);
            this.controllerSwitch = controllerSwitch;
            this.dpidMap = Collections.unmodifiableMap(new LinkedHashMap<>(dpidMap));
            this.portMap = Collections.unmodifiableMap(new LinkedHashMap<>(portMap));
        }

        public static String directedKey(String u, String v) {
            return u + "->" + v;
        }
    }

    /** 单个主动探测包（Packet-Out）的规格说明。 */
    public static final class ProbePacketSpec {
        public final int packetId;
        public final String category;
        public final EdgeKey targetEdge;
        public final List<String> path;

        public ProbePacketSpec(int packetId, String category, EdgeKey targetEdge, List<String> path) {
            this.packetId = packetId;
            this.category = category;
            this.targetEdge = targetEdge;
            this.path = Collections.unmodifiableList(new ArrayList<>(path));
        }
    }

    /** 乙规划生成的完整探测方案（K = M + 1）。 */
    public static final class ProbePlan {
        public final String controllerSwitch;
        public final int totalPackets;
        public final List<ProbePacketSpec> packets;
        public final Map<String, String> spanningTreeParent;
        public final List<EdgeKey> coveredEdges;

        public ProbePlan(String controllerSwitch,
                         int totalPackets,
                         List<ProbePacketSpec> packets,
                         Map<String, String> spanningTreeParent,
                         List<EdgeKey> coveredEdges) {
            this.controllerSwitch = controllerSwitch;
            this.totalPackets = totalPackets;
            this.packets = Collections.unmodifiableList(new ArrayList<>(packets));
            this.spanningTreeParent = Collections.unmodifiableMap(new LinkedHashMap<>(spanningTreeParent));
            this.coveredEdges = Collections.unmodifiableList(new ArrayList<>(coveredEdges));
        }
    }

    /** 单条探测包的实测往返时间记录。 */
    public static final class RttMeasurement {
        public final int packetId;
        public final List<String> path;
        public final double rttMs;

        public RttMeasurement(int packetId, List<String> path, double rttMs) {
            this.packetId = packetId;
            this.path = Collections.unmodifiableList(new ArrayList<>(path));
            this.rttMs = rttMs;
        }
    }

    /** 线性方程组 / 最小二乘法解算结果。 */
    public static final class DelaySolveResult {
        public final Map<EdgeKey, Double> estimatedLinkDelaysMs;
        public final double estimatedCtrlDelayMs;
        public final int matrixRank;
        public final int numUnknowns;
        public final double maxResidualMs;

        public DelaySolveResult(Map<EdgeKey, Double> estimatedLinkDelaysMs,
                                double estimatedCtrlDelayMs,
                                int matrixRank,
                                int numUnknowns,
                                double maxResidualMs) {
            this.estimatedLinkDelaysMs = Collections.unmodifiableMap(new LinkedHashMap<>(estimatedLinkDelaysMs));
            this.estimatedCtrlDelayMs = estimatedCtrlDelayMs;
            this.matrixRank = matrixRank;
            this.numUnknowns = numUnknowns;
            this.maxResidualMs = maxResidualMs;
        }
    }

    /** 一轮完整探测与解算的持久化报告（供 CLI / REST 对外返回）。 */
    public static final class ProbingReport {
        public final int roundId;
        public final long timestampMs;
        public final TopologySnapshot topology;
        public final ProbePlan plan;
        public final List<RttMeasurement> measurements;
        public final DelaySolveResult result;

        public ProbingReport(int roundId,
                             long timestampMs,
                             TopologySnapshot topology,
                             ProbePlan plan,
                             List<RttMeasurement> measurements,
                             DelaySolveResult result) {
            this.roundId = roundId;
            this.timestampMs = timestampMs;
            this.topology = topology;
            this.plan = plan;
            this.measurements = Collections.unmodifiableList(new ArrayList<>(measurements));
            this.result = result;
        }
    }
}
