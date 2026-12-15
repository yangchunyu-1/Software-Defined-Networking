package com.synx.gwarp;

import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.Objects;

/**
 * 控制平面主动发包（Packet-Out）链路时延测量服务接口与不可变数据结构。
 *
 * <p>与 Python 仿真包 {@code probing_sim/models.py} 保持 1:1 结构对齐，
 * 同时额外保留真实 ONOS 设备 ID（{@code of:0000...}）与真实物理端口号（{@code sport/dport}），
 * 以便直接赋能应用平面 {@code brain/} 进行最小时延选路与真实流表下发。</p>
 */
public interface ProbeService {

    /**
     * 在当前真实 ONOS 拓扑上执行一次完整的主动发包链路时延测量与方程组解算。
     *
     * @param preferredControllerSwitch 指定接入交换机 Sc（可传 "of:000..." 或别名 "S1"，传 null/空串则随机选取）
     * @param seed                      随机选 Sc 的种子（传 null 则每次动态随机）
     * @param rounds                    每个探测包重复采样轮数（取中位数抑制内核/JVM 调度毛刺，建议 3~7）
     * @param perPacketTimeoutMs        单包等待 Packet-In 超时时间（毫秒）
     * @return 完整解算结果与三段式报告
     */
    ProbeCampaignResult runProbeCampaign(
            String preferredControllerSwitch,
            Integer seed,
            int rounds,
            long perPacketTimeoutMs
    );

    /**
     * 获取最近一次测量解算结果（尚未执行过时返回 null）。
     */
    ProbeCampaignResult getLatestResult();

    /**
     * 获取插件当前运行状态摘要。
     */
    Map<String, Object> getPluginStatus();

    /**
     * 归一化无向物理链路键：保证 {@code u} 在自然序上排在 {@code v} 之前。
     */
    final class EdgeKey implements Comparable<EdgeKey> {
        public final String u;
        public final String v;
        public final String uAlias;
        public final String vAlias;

        public EdgeKey(String u, String v, String uAlias, String vAlias) {
            this.u = Objects.requireNonNull(u, "u");
            this.v = Objects.requireNonNull(v, "v");
            this.uAlias = Objects.requireNonNull(uAlias, "uAlias");
            this.vAlias = Objects.requireNonNull(vAlias, "vAlias");
        }

        public String aliasPair() {
            return "(" + uAlias + ", " + vAlias + ")";
        }

        public String aliasKey() {
            return uAlias + "-" + vAlias;
        }

        public String deviceKey() {
            return u + "<->" + v;
        }

        @Override
        public int compareTo(EdgeKey other) {
            int cmp = ProbePlannerSolver.compareSwitchId(this.u, other.u);
            if (cmp != 0) {
                return cmp;
            }
            return ProbePlannerSolver.compareSwitchId(this.v, other.v);
        }

        @Override
        public boolean equals(Object o) {
            if (this == o) {
                return true;
            }
            if (!(o instanceof EdgeKey)) {
                return false;
            }
            EdgeKey edgeKey = (EdgeKey) o;
            return u.equals(edgeKey.u) && v.equals(edgeKey.v);
        }

        @Override
        public int hashCode() {
            return Objects.hash(u, v);
        }

        @Override
        public String toString() {
            return aliasPair();
        }
    }

    /**
     * 兼容应用平面 {@code brain/topo.py} 与 {@code brain/flow.py} 的真实端口带权有向边。
     */
    final class BrainEdge {
        public final long sport;
        public final long dport;
        public final double weight;

        public BrainEdge(long sport, long dport, double weight) {
            this.sport = sport;
            this.dport = dport;
            this.weight = weight;
        }
    }

    /**
     * 单个主动探测包（Packet-Out）的路径规划规格。
     */
    final class ProbePacketPlan {
        public final int packetId;
        public final String category;
        public final EdgeKey targetEdge;
        public final List<String> devicePath;
        public final List<String> displayPath;

        public ProbePacketPlan(
                int packetId,
                String category,
                EdgeKey targetEdge,
                List<String> devicePath,
                List<String> displayPath
        ) {
            this.packetId = packetId;
            this.category = Objects.requireNonNull(category, "category");
            this.targetEdge = targetEdge;
            this.devicePath = Collections.unmodifiableList(devicePath);
            this.displayPath = Collections.unmodifiableList(displayPath);
        }
    }

    /**
     * 单个探测包的真机实测往返时延记录。
     */
    final class ProbeMeasurement {
        public final int packetId;
        public final List<String> displayPath;
        public final double rttMs;
        public final List<Double> roundSamplesMs;

        public ProbeMeasurement(
                int packetId,
                List<String> displayPath,
                double rttMs,
                List<Double> roundSamplesMs
        ) {
            this.packetId = packetId;
            this.displayPath = Collections.unmodifiableList(displayPath);
            this.rttMs = rttMs;
            this.roundSamplesMs = Collections.unmodifiableList(roundSamplesMs);
        }
    }

    /**
     * 方程组最小二乘解算输出。
     */
    final class DelaySolveOutput {
        public final double estimatedCtrlDelayMs;
        public final Map<EdgeKey, Double> estimatedLinkDelaysMs;
        public final int matrixRank;
        public final int numUnknowns;
        public final double maxResidualMs;

        public DelaySolveOutput(
                double estimatedCtrlDelayMs,
                Map<EdgeKey, Double> estimatedLinkDelaysMs,
                int matrixRank,
                int numUnknowns,
                double maxResidualMs
        ) {
            this.estimatedCtrlDelayMs = estimatedCtrlDelayMs;
            this.estimatedLinkDelaysMs = Collections.unmodifiableMap(estimatedLinkDelaysMs);
            this.matrixRank = matrixRank;
            this.numUnknowns = numUnknowns;
            this.maxResidualMs = maxResidualMs;
        }
    }

    /**
     * 一次完整主动探测实验的结构化总结果。
     */
    final class ProbeCampaignResult {
        public final long timestampMs;
        public final long durationMs;
        public final String controllerSwitchDevice;
        public final String controllerSwitchAlias;
        public final Integer seed;
        public final int rounds;
        public final List<String> switches;
        public final Map<String, String> deviceToAlias;
        public final List<EdgeKey> edges;
        public final int totalPackets;
        public final List<ProbePacketPlan> packets;
        public final List<ProbeMeasurement> measurements;
        public final double estimatedCtrlDelayMs;
        public final Map<EdgeKey, Double> estimatedLinkDelaysMs;
        public final int matrixRank;
        public final int numUnknowns;
        public final double maxResidualMs;
        public final Map<String, Map<String, BrainEdge>> brainGraph;
        public final String formattedReport;

        public ProbeCampaignResult(
                long timestampMs,
                long durationMs,
                String controllerSwitchDevice,
                String controllerSwitchAlias,
                Integer seed,
                int rounds,
                List<String> switches,
                Map<String, String> deviceToAlias,
                List<EdgeKey> edges,
                int totalPackets,
                List<ProbePacketPlan> packets,
                List<ProbeMeasurement> measurements,
                double estimatedCtrlDelayMs,
                Map<EdgeKey, Double> estimatedLinkDelaysMs,
                int matrixRank,
                int numUnknowns,
                double maxResidualMs,
                Map<String, Map<String, BrainEdge>> brainGraph,
                String formattedReport
        ) {
            this.timestampMs = timestampMs;
            this.durationMs = durationMs;
            this.controllerSwitchDevice = controllerSwitchDevice;
            this.controllerSwitchAlias = controllerSwitchAlias;
            this.seed = seed;
            this.rounds = rounds;
            this.switches = Collections.unmodifiableList(switches);
            this.deviceToAlias = Collections.unmodifiableMap(deviceToAlias);
            this.edges = Collections.unmodifiableList(edges);
            this.totalPackets = totalPackets;
            this.packets = Collections.unmodifiableList(packets);
            this.measurements = Collections.unmodifiableList(measurements);
            this.estimatedCtrlDelayMs = estimatedCtrlDelayMs;
            this.estimatedLinkDelaysMs = Collections.unmodifiableMap(estimatedLinkDelaysMs);
            this.matrixRank = matrixRank;
            this.numUnknowns = numUnknowns;
            this.maxResidualMs = maxResidualMs;
            this.brainGraph = Collections.unmodifiableMap(brainGraph);
            this.formattedReport = formattedReport;
        }
    }
}
