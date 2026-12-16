package com.synx.gwarp;

import org.onlab.packet.ARP;
import org.onlab.packet.Data;
import org.onlab.packet.Ethernet;
import org.onlab.packet.IPv4;
import org.onlab.packet.Ip4Address;
import org.onlab.packet.IpAddress;
import org.onlab.packet.MacAddress;
import org.onosproject.core.ApplicationId;
import org.onosproject.core.CoreService;
import org.onosproject.net.ConnectPoint;
import org.onosproject.net.Device;
import org.onosproject.net.DeviceId;
import org.onosproject.net.Link;
import org.onosproject.net.PortNumber;
import org.onosproject.net.device.DeviceService;
import org.onosproject.net.flow.DefaultFlowRule;
import org.onosproject.net.flow.DefaultTrafficSelector;
import org.onosproject.net.flow.DefaultTrafficTreatment;
import org.onosproject.net.flow.FlowRule;
import org.onosproject.net.flow.FlowRuleOperations;
import org.onosproject.net.flow.FlowRuleOperationsContext;
import org.onosproject.net.flow.FlowRuleService;
import org.onosproject.net.flow.TrafficSelector;
import org.onosproject.net.flow.TrafficTreatment;
import org.onosproject.net.link.LinkEvent;
import org.onosproject.net.link.LinkListener;
import org.onosproject.net.link.LinkService;
import org.onosproject.net.packet.DefaultOutboundPacket;
import org.onosproject.net.packet.InboundPacket;
import org.onosproject.net.packet.PacketContext;
import org.onosproject.net.packet.PacketPriority;
import org.onosproject.net.packet.PacketProcessor;
import org.onosproject.net.packet.PacketService;
import org.osgi.service.component.ComponentContext;
import org.osgi.service.component.annotations.Activate;
import org.osgi.service.component.annotations.Component;
import org.osgi.service.component.annotations.Deactivate;
import org.osgi.service.component.annotations.Modified;
import org.osgi.service.component.annotations.Reference;
import org.osgi.service.component.annotations.ReferenceCardinality;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Dictionary;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.Executors;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicLong;

/**
 * 网关 ARP 代答 + 通信需求上报 + 主动发包链路时延测量插件（控制平面核心组件）。
 *
 * <p>三条正交职责按以太网帧类型（EtherType）严格隔离，互不干扰：</p>
 * <ul>
 *   <li>{@link ArpResponder}：只处理 ARP（{@code 0x0806}），对虚拟网关 IP 代答并 {@code block()}；</li>
 *   <li>{@link DemandReporter}：只处理 IPv4 首包（{@code 0x0800}），去重后异步 POST 给应用层大脑；</li>
 *   <li>{@link ProbeMeasurer}：只处理实验主动探测帧（{@code 0x88b5}，IEEE 802 Local Experimental），
 *       在真实 OVS 拓扑上按 BFS 生成树 + 基本环路预装临时 OpenFlow 1.3 规则（含 {@code OFPP_IN_PORT}
 *       原路折返），经选定接入交换机 {@code Sc} 发送 {@code Packet-Out} 并测量纳秒级 {@code Packet-In}
 *       往返时延，调用 {@link ProbePlannerSolver} 路径差值法反解全网单跳链路时延。</li>
 * </ul>
 */
@Component(immediate = true, service = ProbeService.class, property = {
        "gatewayIps=10.0.0.254,10.0.1.254",
        "gatewayMac=00:00:00:00:00:fa",
        "processorTier=0",
        // 容器 → 宿主的地址。Docker Desktop(WSL2) 下 host.docker.internal 可直通宿主 8000 端口
        "brainUrl=http://host.docker.internal:8000",
        "demandTtlMs=3000",
        "demandEnabled=true",
        "probeControllerSwitch=",
        "probeRounds=5",
        "probeTimeoutMs=800",
        "topoDebounceMs=800",
        "autoReprobeOnTopoChange=true",
})
public class GwArpComponent implements ProbeService {

    /** IEEE 802 本地实验以太网类型，与 ARP(0x0806)、IPv4(0x0800)、LLDP(0x88cc)、BDDP(0x8942) 完全正交。 */
    public static final short ETH_TYPE_PROBE = (short) 0x88b5;
    public static final int PROBE_MAGIC = 0x53594E58; // "SYNX"
    private static final int PROBE_PAYLOAD_BYTES = 48; // 14 + 48 = 62B，满足以太网最小帧长，避免网卡补零截断
    private static final int PROBE_FLOW_PRIORITY = 55000;
    private static final int PROBE_FLOW_HARD_TIMEOUT_SEC = 60;
    private static final MacAddress PROBE_SRC_MAC = MacAddress.valueOf("02:53:59:4e:58:00");

    private static final String APP_NAME = "com.synx.gwarp";
    private static final String PROP_GATEWAY_IPS = "gatewayIps";
    private static final String PROP_GATEWAY_MAC = "gatewayMac";
    private static final String PROP_PROCESSOR_TIER = "processorTier";
    private static final String PROP_BRAIN_URL = "brainUrl";
    private static final String PROP_DEMAND_TTL_MS = "demandTtlMs";
    private static final String PROP_DEMAND_ENABLED = "demandEnabled";
    private static final String PROP_PROBE_SC = "probeControllerSwitch";
    private static final String PROP_PROBE_ROUNDS = "probeRounds";
    private static final String PROP_PROBE_TIMEOUT_MS = "probeTimeoutMs";
    private static final String PROP_TOPO_DEBOUNCE_MS = "topoDebounceMs";
    private static final String PROP_AUTO_REPROBE = "autoReprobeOnTopoChange";
    private static final int MAX_PROBE_RETRIES = 3;

    private static final String DEFAULT_BRAIN_URL = "http://host.docker.internal:8000";
    private static final long DEFAULT_TTL_MS = 3000L;

    private final Logger log = LoggerFactory.getLogger(getClass());

    // 每次 bundle 激活生成一个新 id：重装后若日志里同时出现两个 id，
    // 就说明旧的 processor 没被 removeProcessor 掉（E4-1 / S4-f 生命周期项的核心判据）
    private final String instanceId = UUID.randomUUID().toString().substring(0, 8);

    @Reference(cardinality = ReferenceCardinality.MANDATORY)
    protected CoreService coreService;

    @Reference(cardinality = ReferenceCardinality.MANDATORY)
    protected PacketService packetService;

    @Reference(cardinality = ReferenceCardinality.MANDATORY)
    protected FlowRuleService flowRuleService;

    @Reference(cardinality = ReferenceCardinality.MANDATORY)
    protected DeviceService deviceService;

    @Reference(cardinality = ReferenceCardinality.MANDATORY)
    protected LinkService linkService;

    private ApplicationId appId;
    private TrafficSelector arpSelector;
    private TrafficSelector ipSelector;
    private InternalPacketProcessor processor;

    private final Set<String> gatewayIps = new LinkedHashSet<>();
    private MacAddress gatewayMac = MacAddress.valueOf("00:00:00:00:00:fa");
    private int processorTier = 0;

    private String brainUrl = DEFAULT_BRAIN_URL;
    private long demandTtlMs = DEFAULT_TTL_MS;
    private boolean demandEnabled = true;

    private String probeControllerSwitch = "";
    private int probeRounds = 5;
    private long probeTimeoutMs = 800L;
    private long topoDebounceMs = 800L;
    private boolean autoReprobeOnTopoChange = true;

    /** ONOS 原生链路事件监听器与防抖调度器（常驻开启，拓扑变更即触发回调与缓存失效）。 */
    private InternalLinkListener linkListener;
    private ScheduledExecutorService topoDebounceExecutor;
    private final Object debounceLock = new Object();
    private ScheduledFuture<?> pendingDebounceTask;
    private final AtomicLong topologyVersion = new AtomicLong(0);
    private final AtomicLong lastProbedTopoVersion = new AtomicLong(-1);
    private final AtomicLong topoEventCount = new AtomicLong(0);
    private final AtomicLong autoReprobeCount = new AtomicLong(0);
    private final AtomicLong abortRetryCount = new AtomicLong(0);
    private volatile long lastTopoEventMs = 0L;
    private volatile String lastTopoEvent = "none";

    /** IPv4 punt 是否已经 requestPackets，用于 @Modified 时幂等地开/关。 */
    private boolean ipRequested = false;

    /** 单线程 + 有界队列：需求是低频事件，单线程天然给 HTTP 限流，且绝不阻塞 packet-in 线程。 */
    private ThreadPoolExecutor httpPool;

    private final ArpResponder arpResponder = new ArpResponder();
    private final DemandReporter demandReporter = new DemandReporter();
    private final ProbeMeasurer probeMeasurer = new ProbeMeasurer();

    @Activate
    protected void activate(ComponentContext context) {
        appId = coreService.registerApplication(APP_NAME);
        applyConfig(context.getProperties());

        arpSelector = DefaultTrafficSelector.builder()
                .matchEthType(Ethernet.TYPE_ARP)
                .build();
        // 与 ARP 选择器严格不相交（0x0800 vs 0x0806）：两个 punt 规则职责互斥
        ipSelector = DefaultTrafficSelector.builder()
                .matchEthType(Ethernet.TYPE_IPV4)
                .build();

        httpPool = new ThreadPoolExecutor(1, 1, 0L, TimeUnit.MILLISECONDS,
                new ArrayBlockingQueue<>(64),
                r -> {
                    Thread t = new Thread(r, "gwarp-demand-http");
                    t.setDaemon(true);   // 守护线程：bundle 卸载后不阻止 JVM 退出
                    return t;
                },
                (r, executor) -> demandReporter.onQueueFull());

        // 上送规则：HIGH(60000) > core 的 ARP punt(40000)，便于在 dump-flows 里单独辨认
        packetService.requestPackets(arpSelector, PacketPriority.HIGH, appId);
        syncDemandSubscription();

        processor = new InternalPacketProcessor();
        packetService.addProcessor(processor, PacketProcessor.director(processorTier));

        topoDebounceExecutor = Executors.newSingleThreadScheduledExecutor(r -> {
            Thread t = new Thread(r, "gwarp-topo-debounce");
            t.setDaemon(true);
            return t;
        });
        linkListener = new InternalLinkListener();
        linkService.addListener(linkListener);

        log.info("[GwArp][{}] ACTIVE appId={} punt=eth_type=0x0806/priority={} "
                        + "processor=director({}) gatewayIps={} gatewayMac={}",
                instanceId, appId, PacketPriority.HIGH.priorityValue(), processorTier, gatewayIps, gatewayMac);
        log.info("[GwArp][{}] DEMAND enabled={} brainUrl={} ttl={}ms ipPunt=eth_type=0x0800/priority={}",
                instanceId, demandEnabled, brainUrl, demandTtlMs, PacketPriority.REACTIVE.priorityValue());
        log.info("[GwArp][{}] PROBE ready eth_type=0x88b5 rest=/onos/gwarp/probe/run defaultRounds={} "
                        + "linkListener=ON debounce={}ms autoReprobe={}",
                instanceId, probeRounds, topoDebounceMs, autoReprobeOnTopoChange);
    }

    @Modified
    protected void modified(ComponentContext context) {
        applyConfig(context.getProperties());
        // 优先级变更必须重新注册处理器，否则 addProcessor 传入的 tier 不会生效
        if (processor != null) {
            packetService.removeProcessor(processor);
        }
        processor = new InternalPacketProcessor();
        packetService.addProcessor(processor, PacketProcessor.director(processorTier));
        syncDemandSubscription();
        log.info("[GwArp][{}] RECONFIG processor=director({}) gatewayIps={} gatewayMac={} "
                        + "demandEnabled={} brainUrl={} ttl={}ms probeSc={} probeRounds={}",
                instanceId, processorTier, gatewayIps, gatewayMac,
                demandEnabled, brainUrl, demandTtlMs, probeControllerSwitch, probeRounds);
    }

    @Deactivate
    protected void deactivate() {
        if (linkListener != null) {
            linkService.removeListener(linkListener);
            linkListener = null;
        }
        synchronized (debounceLock) {
            if (pendingDebounceTask != null) {
                pendingDebounceTask.cancel(false);
                pendingDebounceTask = null;
            }
        }
        if (topoDebounceExecutor != null) {
            topoDebounceExecutor.shutdownNow();
            topoDebounceExecutor = null;
        }
        probeMeasurer.cancelAllPending();
        // 与 @Activate 严格成对：漏掉任一，重装后会出现两个处理器 / 残留 punt 规则
        if (processor != null) {
            packetService.removeProcessor(processor);
            processor = null;
        }
        if (arpSelector != null && appId != null) {
            packetService.cancelPackets(arpSelector, PacketPriority.HIGH, appId);
        }
        if (ipSelector != null && appId != null && ipRequested) {
            packetService.cancelPackets(ipSelector, PacketPriority.REACTIVE, appId);
            ipRequested = false;
        }
        if (httpPool != null) {
            httpPool.shutdownNow();
            httpPool = null;
        }
        if (appId != null) {
            flowRuleService.removeFlowRulesById(appId);
        }
        log.info("[GwArp][{}] DEACTIVATED processor removed, arp/ip punt request cancelled "
                        + "(punt flow is owned by core; ONOS withdraws it only when the device is online)",
                instanceId);
    }

    @Override
    public ProbeCampaignResult runProbeCampaign(
            String preferredControllerSwitch,
            Integer seed,
            int rounds,
            long perPacketTimeoutMs
    ) {
        String effectiveSc = (preferredControllerSwitch != null && !preferredControllerSwitch.trim().isEmpty())
                ? preferredControllerSwitch.trim()
                : (probeControllerSwitch.isEmpty() ? null : probeControllerSwitch);
        int effectiveRounds = rounds > 0 ? Math.min(rounds, 30) : probeRounds;
        long effectiveTimeout = perPacketTimeoutMs > 0 ? perPacketTimeoutMs : probeTimeoutMs;
        return probeMeasurer.executeCampaign(effectiveSc, seed, effectiveRounds, effectiveTimeout);
    }

    @Override
    public ProbeCampaignResult getLatestResult() {
        return probeMeasurer.latestResult;
    }

    @Override
    public Map<String, Object> getPluginStatus() {
        Map<String, Object> st = new LinkedHashMap<>();
        st.put("ok", true);
        st.put("appName", APP_NAME);
        st.put("instanceId", instanceId);
        st.put("processorTier", processorTier);
        st.put("gatewayIps", String.join(",", gatewayIps));
        st.put("gatewayMac", gatewayMac.toString());
        st.put("demandEnabled", demandEnabled);
        st.put("brainUrl", brainUrl);
        st.put("probeEthType", "0x88b5");
        st.put("linkListenerActive", linkListener != null);
        st.put("topoDebounceMs", topoDebounceMs);
        st.put("autoReprobeOnTopoChange", autoReprobeOnTopoChange);
        st.put("topologyVersion", topologyVersion.get());
        st.put("topoEventCount", topoEventCount.get());
        st.put("autoReprobeCount", autoReprobeCount.get());
        st.put("abortRetryCount", abortRetryCount.get());
        st.put("lastTopoEventMs", lastTopoEventMs);
        st.put("lastTopoEvent", lastTopoEvent);
        ProbeCampaignResult latest = probeMeasurer.latestResult;
        st.put("hasProbeResult", latest != null);
        if (latest != null) {
            st.put("latestProbeTimestampMs", latest.timestampMs);
            st.put("latestControllerSwitch", latest.controllerSwitchAlias);
            st.put("latestNumSwitches", latest.switches.size());
            st.put("latestNumLinks", latest.edges.size());
        }
        return st;
    }

    private void syncDemandSubscription() {
        if (ipSelector == null || appId == null) {
            return;
        }
        boolean want = demandEnabled && httpPool != null;
        if (want == ipRequested) {
            return;
        }
        if (want) {
            packetService.requestPackets(ipSelector, PacketPriority.REACTIVE, appId);
        } else {
            packetService.cancelPackets(ipSelector, PacketPriority.REACTIVE, appId);
        }
        ipRequested = want;
    }

    private void applyConfig(Dictionary<String, Object> props) {
        if (props == null) {
            return;
        }
        String ips = asCsv(props.get(PROP_GATEWAY_IPS));
        String mac = asCsv(props.get(PROP_GATEWAY_MAC));
        String tier = asCsv(props.get(PROP_PROCESSOR_TIER));

        gatewayIps.clear();
        if (ips != null && !ips.trim().isEmpty()) {
            for (String s : ips.split(",")) {
                String v = s.trim();
                if (!v.isEmpty()) {
                    gatewayIps.add(v);
                }
            }
        }
        if (mac != null && !mac.trim().isEmpty()) {
            gatewayMac = MacAddress.valueOf(mac.trim());
        }
        if (tier != null) {
            try {
                processorTier = Integer.parseInt(tier.trim());
            } catch (NumberFormatException e) {
                log.warn("[GwArp] processorTier 解析失败: {}", tier);
            }
        }

        String url = asCsv(props.get(PROP_BRAIN_URL));
        if (url != null && !url.trim().isEmpty()) {
            String v = url.trim();
            while (v.endsWith("/")) {
                v = v.substring(0, v.length() - 1);
            }
            brainUrl = v;
        }
        String ttl = asCsv(props.get(PROP_DEMAND_TTL_MS));
        if (ttl != null && !ttl.trim().isEmpty()) {
            try {
                long v = Long.parseLong(ttl.trim());
                if (v > 0) {
                    demandTtlMs = v;
                }
            } catch (NumberFormatException e) {
                log.warn("[GwArp] demandTtlMs 解析失败: {}", ttl);
            }
        }
        String enabled = asCsv(props.get(PROP_DEMAND_ENABLED));
        if (enabled != null && !enabled.trim().isEmpty()) {
            demandEnabled = Boolean.parseBoolean(enabled.trim());
        }

        String pSc = asCsv(props.get(PROP_PROBE_SC));
        if (pSc != null) {
            probeControllerSwitch = pSc.trim();
        }
        String pRounds = asCsv(props.get(PROP_PROBE_ROUNDS));
        if (pRounds != null && !pRounds.trim().isEmpty()) {
            try {
                int r = Integer.parseInt(pRounds.trim());
                if (r > 0) {
                    probeRounds = r;
                }
            } catch (NumberFormatException e) {
                log.warn("[GwArp] probeRounds 解析失败: {}", pRounds);
            }
        }
        String pTimeout = asCsv(props.get(PROP_PROBE_TIMEOUT_MS));
        if (pTimeout != null && !pTimeout.trim().isEmpty()) {
            try {
                long t = Long.parseLong(pTimeout.trim());
                if (t > 0) {
                    probeTimeoutMs = t;
                }
            } catch (NumberFormatException e) {
                log.warn("[GwArp] probeTimeoutMs 解析失败: {}", pTimeout);
            }
        }
        String debounce = asCsv(props.get(PROP_TOPO_DEBOUNCE_MS));
        if (debounce != null && !debounce.trim().isEmpty()) {
            try {
                long d = Long.parseLong(debounce.trim());
                if (d >= 50) {
                    topoDebounceMs = d;
                }
            } catch (NumberFormatException e) {
                log.warn("[GwArp] topoDebounceMs 解析失败: {}", debounce);
            }
        }
        String autoReprobe = asCsv(props.get(PROP_AUTO_REPROBE));
        if (autoReprobe != null && !autoReprobe.trim().isEmpty()) {
            autoReprobeOnTopoChange = Boolean.parseBoolean(autoReprobe.trim());
        }
    }

    private static String asCsv(Object raw) {
        if (raw == null) {
            return null;
        }
        if (raw instanceof String[]) {
            return String.join(",", (String[]) raw);
        }
        String s = String.valueOf(raw);
        return "null".equals(s) ? null : s;
    }

    private void emit(Ethernet eth, ConnectPoint out) {
        TrafficTreatment treatment = DefaultTrafficTreatment.builder()
                .setOutput(out.port())
                .build();
        packetService.emit(new DefaultOutboundPacket(out.deviceId(), treatment,
                ByteBuffer.wrap(eth.serialize())));
    }

    /**
     * 单一 PacketProcessor 按 EtherType 分派三条职责，保证生命周期严格成对。
     * 注意：必须在进入方法的第一时间采集 {@code System.nanoTime()}，避免解析开销污染探测 RTT。
     */
    private class InternalPacketProcessor implements PacketProcessor {

        @Override
        public void process(PacketContext context) {
            final long recvNanos = System.nanoTime();
            try {
                InboundPacket inPkt = context.inPacket();
                Ethernet eth = inPkt.parsed();
                if (eth == null) {
                    return;
                }
                short type = eth.getEtherType();
                if (type == ETH_TYPE_PROBE) {
                    probeMeasurer.handlePacketIn(context, eth, recvNanos);
                } else if (type == Ethernet.TYPE_ARP) {
                    arpResponder.handle(context, eth);
                } else if (type == Ethernet.TYPE_IPV4) {
                    demandReporter.handle(context, eth);
                }
            } catch (RuntimeException e) {
                log.warn("[GwArp][{}] 处理异常已忽略: {}", instanceId, e.toString());
            }
        }
    }

    /** 原有 ARP 代答逻辑，行为一字不改（E4-1 / E4-2 / S4-f 判据基线）。 */
    private class ArpResponder {

        void handle(PacketContext context, Ethernet eth) {
            if (context.isHandled()) {
                return;
            }
            if (!(eth.getPayload() instanceof ARP)) {
                return;
            }

            ARP arp = (ARP) eth.getPayload();
            if (arp.getOpCode() != ARP.OP_REQUEST) {
                return;
            }

            ConnectPoint cp = context.inPacket().receivedFrom();
            Ip4Address target = Ip4Address.valueOf(arp.getTargetProtocolAddress());

            log.info("[GwArp][{}] PACKET-IN arp.request tpa={} in={}/{} srcMac={} handled={}",
                    instanceId, target, cp.deviceId(), cp.port(), eth.getSourceMAC(), context.isHandled());

            if (!gatewayIps.contains(target.toString())) {
                log.info("[GwArp][{}] MISS tpa={} -> 放行，交给后续处理器（proxyarp / fwd）", instanceId, target);
                return;
            }

            Ethernet reply = ARP.buildArpReply(target, gatewayMac, eth);
            emit(reply, cp);
            context.block();
            log.info("[GwArp][{}] HIT tpa={} reply srcMac={} out={}/{} isHandled={}",
                    instanceId, target, gatewayMac, cp.deviceId(), cp.port(), context.isHandled());
        }
    }

    /** 原有 IPv4 首包需求上报逻辑，行为保持不变。 */
    private class DemandReporter {

        private final Map<String, Long> suppressUntil = new ConcurrentHashMap<>();
        private final AtomicLong reported = new AtomicLong();
        private final AtomicLong suppressed = new AtomicLong();
        private final AtomicLong failed = new AtomicLong();
        private final AtomicLong dropped = new AtomicLong();

        private volatile long lastFailLogAt = 0L;
        private volatile long lastCleanupAt = 0L;

        void handle(PacketContext context, Ethernet eth) {
            if (!demandEnabled || httpPool == null) {
                return;
            }
            if (!(eth.getPayload() instanceof IPv4)) {
                return;
            }

            IPv4 ip = (IPv4) eth.getPayload();
            String src = IpAddress.valueOf(ip.getSourceAddress()).toString();
            String dst = IpAddress.valueOf(ip.getDestinationAddress()).toString();
            int proto = ip.getProtocol() & 0xff;

            if (src.startsWith("0.") || dst.endsWith(".255") || dst.equals("255.255.255.255")) {
                return;
            }
            if (src.equals(dst)) {
                return;
            }

            String key = pairKey(src, dst, proto);
            final long now = System.currentTimeMillis();
            if (isSuppressed(key, now)) {
                long n = suppressed.incrementAndGet();
                if (n % 20 == 1) {
                    log.debug("[GwArp][{}] DEMAND-SUPPRESS key={} suppressed={}", instanceId, key, n);
                }
                return;
            }

            try {
                httpPool.execute(() -> post(key, src, dst));
            } catch (RejectedExecutionException e) {
                onQueueFull();
            }
        }

        private boolean isSuppressed(String key, long now) {
            final boolean[] go = {false};
            suppressUntil.compute(key, (k, until) -> {
                if (until != null && now < until) {
                    return until;
                }
                go[0] = true;
                return now + demandTtlMs;
            });
            return !go[0];
        }

        private String pairKey(String a, String b, int proto) {
            return (a.compareTo(b) <= 0 ? a + "|" + b : b + "|" + a) + "|" + proto;
        }

        private void post(String key, String src, String dst) {
            HttpURLConnection conn = null;
            int code;
            try {
                conn = (HttpURLConnection) new URL(brainUrl + "/api/route").openConnection();
                conn.setRequestMethod("POST");
                conn.setConnectTimeout(500);
                conn.setReadTimeout(2000);
                conn.setDoOutput(true);
                conn.setRequestProperty("Content-Type", "application/json");
                String body = "{\"src\":\"" + src + "\",\"dst\":\"" + dst
                        + "\",\"both\":true,\"source\":\"auto\"}";
                try (OutputStream os = conn.getOutputStream()) {
                    os.write(body.getBytes(StandardCharsets.UTF_8));
                }
                code = conn.getResponseCode();
                if (code / 100 == 2) {
                    reported.incrementAndGet();
                    log.info("[GwArp][{}] DEMAND-SENT key={} http={} reports={} suppressed={} failed={}",
                            instanceId, key, code, reported.get(), suppressed.get(), failed.get());
                    maybeCleanup(System.currentTimeMillis());
                } else {
                    onFailure(key, "http=" + code);
                }
            } catch (Exception e) {
                onFailure(key, e.getClass().getSimpleName() + ":" + e.getMessage());
            } finally {
                if (conn != null) {
                    conn.disconnect();
                }
            }
        }

        private void onFailure(String key, String why) {
            long n = failed.incrementAndGet();
            long backoff = why.startsWith("http=404") ? 3000L : 2000L;
            long now = System.currentTimeMillis();
            suppressUntil.put(key, now + Math.max(backoff, demandTtlMs));

            if (now - lastFailLogAt > 5000L) {
                lastFailLogAt = now;
                log.warn("[GwArp][{}] DEMAND-FAIL key={} reason={} failed={} (brainUrl={}) — "
                                + "本次不报，已退避 {}ms",
                        instanceId, key, why, n, brainUrl, backoff);
            }
        }

        void onQueueFull() {
            long n = dropped.incrementAndGet();
            if (n % 20 == 1) {
                log.warn("[GwArp][{}] DEMAND-QUEUE-FULL dropped={} —— 上报队列满，丢弃本次", instanceId, n);
            }
        }

        private void maybeCleanup(long now) {
            if (now - lastCleanupAt < 60_000L) {
                return;
            }
            lastCleanupAt = now;
            long stale = now - 10 * demandTtlMs;
            suppressUntil.entrySet().removeIf(e -> e.getValue() < stale);
        }
    }

    /**
     * ONOS 原生链路事件监听器（常驻开启）：
     * <p>一旦感知到 DIRECT 链路的新增、更新或断开，立即递增拓扑版本号、使旧缓存失效、
     * 截停正在进行中的脏探测，并通过单线程防抖调度器在拓扑静默 {@code topoDebounceMs} 后
     * 自动重新执行一次完整链路时延探测。</p>
     */
    private class InternalLinkListener implements LinkListener {

        @Override
        public void event(LinkEvent event) {
            if (event == null || event.subject() == null) {
                return;
            }
            Link link = event.subject();
            if (link.type() != Link.Type.DIRECT) {
                return;
            }
            LinkEvent.Type type = event.type();
            if (type != LinkEvent.Type.LINK_ADDED
                    && type != LinkEvent.Type.LINK_REMOVED
                    && type != LinkEvent.Type.LINK_UPDATED) {
                return;
            }

            long ver = topologyVersion.incrementAndGet();
            topoEventCount.incrementAndGet();
            lastTopoEventMs = System.currentTimeMillis();
            String summary = type.name() + " " + link.src().deviceId() + ":" + link.src().port()
                    + "->" + link.dst().deviceId() + ":" + link.dst().port();
            lastTopoEvent = summary;
            log.info("[GwArp][{}] LINK-EVENT ver={} {}", instanceId, ver, summary);

            // 1. 立即失效旧缓存，若当前正在探测则瞬间唤醒并截停本轮探测
            probeMeasurer.onTopologyChanged(ver, summary);

            // 2. 防抖调度：连续事件不断重置定时器，静默 topoDebounceMs 后再统一回调
            scheduleDebouncedTopoCallback(ver, summary);
        }
    }

    private void scheduleDebouncedTopoCallback(long triggerVer, String summary) {
        ScheduledExecutorService exec = this.topoDebounceExecutor;
        if (exec == null || exec.isShutdown()) {
            return;
        }
        synchronized (debounceLock) {
            if (pendingDebounceTask != null && !pendingDebounceTask.isDone()) {
                pendingDebounceTask.cancel(false);
            }
            long delayMs = Math.max(50L, topoDebounceMs);
            pendingDebounceTask = exec.schedule(
                    () -> onTopologySettled(triggerVer, summary),
                    delayMs,
                    TimeUnit.MILLISECONDS
            );
        }
    }

    private void onTopologySettled(long triggerVer, String summary) {
        long currentVer = topologyVersion.get();
        if (currentVer != triggerVer) {
            return;
        }
        log.info("[GwArp][{}] TOPO-DEBOUNCED ver={} settledAfter={}ms autoReprobe={} lastEvent={}",
                instanceId, currentVer, topoDebounceMs, autoReprobeOnTopoChange, summary);
        if (!autoReprobeOnTopoChange) {
            return;
        }
        if (lastProbedTopoVersion.get() == currentVer && probeMeasurer.latestResult != null) {
            log.info("[GwArp][{}] AUTO-REPROBE skipped: ver={} already probed", instanceId, currentVer);
            return;
        }
        if (!deviceService.getAvailableDevices(Device.Type.SWITCH).iterator().hasNext()) {
            log.info("[GwArp][{}] AUTO-REPROBE skipped: no available switches", instanceId);
            return;
        }
        try {
            String effectiveSc = probeControllerSwitch.isEmpty() ? null : probeControllerSwitch;
            ProbeCampaignResult res = probeMeasurer.executeCampaignIfStale(
                    currentVer, effectiveSc, null, probeRounds, probeTimeoutMs
            );
            if (res == null) {
                log.info("[GwArp][{}] AUTO-REPROBE skipped under lock: ver={} already probed",
                        instanceId, currentVer);
                return;
            }
            long count = autoReprobeCount.incrementAndGet();
            log.info("[GwArp][{}] AUTO-REPROBE-DONE count={} ver={} switches={} links={} duration={}ms",
                    instanceId, count, currentVer, res.switches.size(), res.edges.size(), res.durationMs);
        } catch (IllegalStateException e) {
            log.warn("[GwArp][{}] AUTO-REPROBE skipped/failed (ver={}): {}",
                    instanceId, currentVer, e.getMessage());
        } catch (RuntimeException e) {
            log.warn("[GwArp][{}] AUTO-REPROBE unexpected error (ver={}): {}",
                    instanceId, currentVer, e.toString());
        }
    }

    private static final class TopologyChangedException extends RuntimeException {
        TopologyChangedException(String message) {
            super(message);
        }
    }

    /**
     * 真机主动发包（Packet-Out）链路时延测量引擎。
     *
     * <p>工作流：</p>
     * <ol>
     *   <li>从 {@link DeviceService} 与 {@link LinkService} 提取当前在线交换机与双向 ACTIVE 物理链路；</li>
     *   <li>确定单点探测进出交换机 {@code Sc}（支持显式指定或随机选择），调用 {@link ProbePlannerSolver}
     *       构造 {@code K = M + 1} 条探测路径；</li>
     *   <li>一次性批量预装全部临时 OpenFlow 1.3 探测流表（{@code priority=55000, eth_type=0x88b5}，
     *       树叶折返点使用 {@code PortNumber.IN_PORT}），并通过 {@link FlowRuleOperationsContext} 等待下发完成；</li>
     *   <li>先执行 1 轮不计时的预热发包（把 OVS 内核 megaflow 快径热起来，消除首包 userspace upcall 毛刺），
     *       再执行 {@code rounds} 轮纳秒级计时探测，每包取多轮中位数；</li>
     *   <li>在 {@code finally} 中立即撤销本轮全部临时流表，调用路径差值法解算全网单跳时延并生成报告。</li>
     * </ol>
     */
    private class ProbeMeasurer {

        private final Object campaignLock = new Object();
        private final AtomicInteger runSequence = new AtomicInteger(0);
        private final AtomicBoolean probing = new AtomicBoolean(false);
        private final Map<String, CompletableFuture<Long>> pendingFutures = new ConcurrentHashMap<>();
        private volatile ProbeCampaignResult latestResult = null;

        void onTopologyChanged(long newVersion, String reason) {
            // 拓扑变化后旧时延权重图立即失效，避免应用平面读到已断链的陈旧缓存
            this.latestResult = null;
            if (probing.get()) {
                TopologyChangedException abort = new TopologyChangedException(
                        "拓扑变更 (ver=" + newVersion + "): " + reason
                );
                for (CompletableFuture<Long> f : pendingFutures.values()) {
                    f.completeExceptionally(abort);
                }
            }
        }

        void cancelAllPending() {
            for (CompletableFuture<Long> f : pendingFutures.values()) {
                f.cancel(true);
            }
            pendingFutures.clear();
        }

        void handlePacketIn(PacketContext context, Ethernet eth, long recvNanos) {
            byte[] payloadBytes = extractPayloadBytes(context, eth);
            if (payloadBytes == null || payloadBytes.length < 24) {
                return;
            }
            ByteBuffer buf = ByteBuffer.wrap(payloadBytes);
            int magic = buf.getInt();
            if (magic != PROBE_MAGIC) {
                return;
            }
            int runId = buf.getInt();
            int packetId = buf.getInt();
            int roundIdx = buf.getInt();

            // 拦截我们自己的探测包，绝不交给后续处理器泛洪
            context.block();

            String key = pendingKey(runId, packetId, roundIdx);
            CompletableFuture<Long> future = pendingFutures.remove(key);
            if (future != null) {
                future.complete(recvNanos);
            }
        }

        private byte[] extractPayloadBytes(PacketContext context, Ethernet eth) {
            if (eth.getPayload() instanceof Data) {
                return ((Data) eth.getPayload()).getData();
            }
            ByteBuffer raw = context.inPacket().unparsed();
            if (raw == null || raw.remaining() < 14 + 24) {
                return null;
            }
            ByteBuffer dup = raw.duplicate();
            dup.position(dup.position() + 14);
            byte[] out = new byte[dup.remaining()];
            dup.get(out);
            return out;
        }

        ProbeCampaignResult executeCampaignIfStale(
                long expectedTopoVersion,
                String preferredSc,
                Integer seed,
                int rounds,
                long perPacketTimeoutMs
        ) {
            synchronized (campaignLock) {
                if (topologyVersion.get() != expectedTopoVersion) {
                    return null;
                }
                if (lastProbedTopoVersion.get() == expectedTopoVersion && latestResult != null) {
                    return null;
                }
                return executeCampaignLocked(preferredSc, seed, rounds, perPacketTimeoutMs);
            }
        }

        ProbeCampaignResult executeCampaign(
                String preferredSc,
                Integer seed,
                int rounds,
                long perPacketTimeoutMs
        ) {
            synchronized (campaignLock) {
                return executeCampaignLocked(preferredSc, seed, rounds, perPacketTimeoutMs);
            }
        }

        private ProbeCampaignResult executeCampaignLocked(
                String preferredSc,
                Integer seed,
                int rounds,
                long perPacketTimeoutMs
        ) {
                for (int attempt = 1; attempt <= MAX_PROBE_RETRIES; attempt++) {
                    try {
                        return executeCampaignOnce(preferredSc, seed, rounds, perPacketTimeoutMs);
                    } catch (TopologyChangedException tce) {
                        abortRetryCount.incrementAndGet();
                        log.warn("[GwArp][{}] PROBE-ABORTED-TOPO-CHANGE attempt={}/{} reason={}",
                                instanceId, attempt, MAX_PROBE_RETRIES, tce.getMessage());
                        if (attempt == MAX_PROBE_RETRIES) {
                            throw new IllegalStateException(
                                    "探测期间拓扑持续抖动，已达到最大重试次数 (" + MAX_PROBE_RETRIES
                                            + ")，请待网络稳定后重试: " + tce.getMessage()
                            );
                        }
                        waitForTopologyQuiet();
                    }
                }
                throw new IllegalStateException("探测失败");
        }

        private void waitForTopologyQuiet() {
            long quietWindowMs = Math.max(100L, topoDebounceMs);
            long deadline = System.currentTimeMillis() + quietWindowMs * 4;
            while (System.currentTimeMillis() < deadline) {
                long verBefore = topologyVersion.get();
                sleepQuietly(quietWindowMs);
                if (topologyVersion.get() == verBefore) {
                    return;
                }
            }
        }

        private void ensureTopologyUnchanged(long startTopoVersion) {
            if (topologyVersion.get() != startTopoVersion) {
                throw new TopologyChangedException(
                        "探测期间拓扑版本号变化 (" + startTopoVersion + " -> " + topologyVersion.get() + ")"
                );
            }
        }

        private ProbeCampaignResult executeCampaignOnce(
                String preferredSc,
                Integer seed,
                int rounds,
                long perPacketTimeoutMs
        ) {
                final long startWallMs = System.currentTimeMillis();
                final long startTopoVersion = topologyVersion.get();
                final int runId = (runSequence.incrementAndGet() & 0x7fff);

                // 1. 读取当前在线交换机与双向 ACTIVE DIRECT 链路
                List<String> switches = new ArrayList<>();
                for (Device dev : deviceService.getAvailableDevices(Device.Type.SWITCH)) {
                    switches.add(dev.id().toString());
                }
                switches.sort(ProbePlannerSolver::compareSwitchId);
                if (switches.isEmpty()) {
                    throw new IllegalStateException("当前 ONOS 没有在线交换机，请先启动 Mininet 拓扑");
                }

                Map<String, String> deviceToAlias = new LinkedHashMap<>();
                Map<String, String> aliasToDevice = new HashMap<>();
                Set<String> usedAliases = new HashSet<>();
                for (int i = 0; i < switches.size(); i++) {
                    String devId = switches.get(i);
                    String alias = ProbePlannerSolver.toAlias(devId);
                    if (!usedAliases.add(alias)) {
                        alias = "S" + (i + 1);
                        usedAliases.add(alias);
                    }
                    deviceToAlias.put(devId, alias);
                    aliasToDevice.put(alias.toUpperCase(), devId);
                }

                // 只保留两个方向均已发现且端口对应的物理链路
                Map<String, Map<String, Edge>> discovered = new HashMap<>();
                for (String sw : switches) {
                    discovered.put(sw, new HashMap<>());
                }
                for (Link link : linkService.getActiveLinks()) {
                    if (link.type() != Link.Type.DIRECT || link.state() != Link.State.ACTIVE) {
                        continue;
                    }
                    String u = link.src().deviceId().toString();
                    String v = link.dst().deviceId().toString();
                    if (!discovered.containsKey(u) || !discovered.containsKey(v) || u.equals(v)) {
                        continue;
                    }
                    Edge edge = ProbePlannerSolver.normalizeEdge(u, v,
                            link.src().port().toLong(), link.dst().port().toLong(), deviceToAlias);
                    discovered.get(u).put(v, edge);
                }

                List<Edge> orderedEdges = new ArrayList<>();
                for (String u : switches) {
                    for (Edge edge : discovered.get(u).values()) {
                        if (!u.equals(edge.u)) {
                            continue;
                        }
                        Edge reverse = discovered.get(edge.v).get(u);
                        if (reverse != null && edge.uPort == reverse.uPort && edge.vPort == reverse.vPort) {
                            orderedEdges.add(edge);
                        }
                    }
                }
                Collections.sort(orderedEdges);
                Map<String, Map<String, Edge>> adjacency =
                        ProbePlannerSolver.buildAdjacency(switches, orderedEdges);

                // 2. 解析或随机挑选单点探测进出交换机 Sc
                String scDevice = resolveControllerSwitch(preferredSc, seed, switches, aliasToDevice);
                String scAlias = deviceToAlias.get(scDevice);

                // 3. 调用规划器生成 K = M + 1 个探测包
                List<ProbePacketPlan> packets = ProbePlannerSolver.planProbingPaths(
                        switches, orderedEdges, adjacency, scDevice, deviceToAlias
                );

                // 4. 构建全部临时 OpenFlow 1.3 探测规则并批量安装
                List<FlowRule> probeRules = buildCampaignFlowRules(runId, packets, adjacency);
                log.info("[GwArp][{}] PROBE-START runId={} switches={} links={} packets={} Sc={}({}) rules={} rounds={}",
                        instanceId, runId, switches.size(), orderedEdges.size(),
                        packets.size(), scAlias, scDevice, probeRules.size(), rounds);

                applyRulesWithBarrier(probeRules, true);
                probing.set(true);
                try {
                    // 给 OVS 流表落地留一个极短安全窗口，再做 1 轮不计时的快径预热（消除首包 megaflow upcall 毛刺）
                    sleepQuietly(40L);
                    ensureTopologyUnchanged(startTopoVersion);
                    for (ProbePacketPlan pkt : packets) {
                        ensureTopologyUnchanged(startTopoVersion);
                        sendSingleProbe(runId, pkt, 0, adjacency, perPacketTimeoutMs, false);
                    }

                    // 5. 正式执行 rounds 轮计时测量（每轮按 Packet 1..K 依次采样，降低并发排队自干扰）
                    Map<Integer, List<Double>> samplesByPacket = new HashMap<>();
                    for (ProbePacketPlan pkt : packets) {
                        samplesByPacket.put(pkt.packetId, new ArrayList<>(rounds));
                    }

                    for (int roundIdx = 1; roundIdx <= rounds; roundIdx++) {
                        for (ProbePacketPlan pkt : packets) {
                            ensureTopologyUnchanged(startTopoVersion);
                            double rttMs = sendSingleProbe(
                                    runId, pkt, roundIdx, adjacency, perPacketTimeoutMs, true
                            );
                            ensureTopologyUnchanged(startTopoVersion);
                            samplesByPacket.get(pkt.packetId).add(rttMs);
                        }
                    }

                    ensureTopologyUnchanged(startTopoVersion);
                    List<ProbeMeasurement> measurements = new ArrayList<>(packets.size());
                    for (ProbePacketPlan pkt : packets) {
                        List<Double> samples = samplesByPacket.get(pkt.packetId);
                        double medianRtt = ProbePlannerSolver.median(samples);
                        measurements.add(new ProbeMeasurement(
                                pkt.packetId, pkt.displayPath, medianRtt, samples
                        ));
                    }

                    // 6. 路径差值法解算全网单跳链路时延
                    DelaySolveOutput solved = ProbePlannerSolver.solveLinkDelays(
                            orderedEdges, packets, measurements, deviceToAlias
                    );


                    String report = ProbePlannerSolver.formatProbingReport(
                            switches, deviceToAlias, orderedEdges, scDevice, seed, rounds,
                            packets, measurements, solved
                    );

                    long durationMs = System.currentTimeMillis() - startWallMs;
                    ProbeCampaignResult campaignResult = new ProbeCampaignResult(
                            startWallMs,
                            durationMs,
                            scDevice,
                            scAlias,
                            seed,
                            rounds,
                            switches,
                            deviceToAlias,
                            orderedEdges,
                            packets.size(),
                            packets,
                            measurements,
                            solved.estimatedCtrlDelayMs,
                            solved.estimatedLinkDelaysMs,
                            adjacency,
                            report
                    );
                    ensureTopologyUnchanged(startTopoVersion);
                    this.latestResult = campaignResult;
                    lastProbedTopoVersion.set(startTopoVersion);
                    log.info("[GwArp][{}] PROBE-DONE runId={} duration={}ms ctrlDelay={}ms solvedLinks={}/{}",
                            instanceId, runId, durationMs,
                            String.format("%.3f", solved.estimatedCtrlDelayMs),
                            solved.estimatedLinkDelaysMs.size(), orderedEdges.size());
                    return campaignResult;
                } finally {
                    probing.set(false);
                    // 7. 无论成功、拓扑截停或超时异常，立即撤销全部临时探测流表，绝不污染交换机常规转发
                    applyRulesWithBarrier(probeRules, false);
                }
        }

        private String resolveControllerSwitch(
                String preferredSc,
                Integer seed,
                List<String> switches,
                Map<String, String> aliasToDevice
        ) {
            if (preferredSc != null && !preferredSc.isEmpty()) {
                if (switches.contains(preferredSc)) {
                    return preferredSc;
                }
                String byAlias = aliasToDevice.get(preferredSc.toUpperCase());
                if (byAlias != null) {
                    return byAlias;
                }
                throw new IllegalArgumentException(
                        "指定的接入交换机不存在或不在线: " + preferredSc + " (当前在线: " + switches + ")"
                );
            }
            Random rng = (seed != null) ? new Random(seed) : new Random();
            return switches.get(rng.nextInt(switches.size()));
        }

        private List<FlowRule> buildCampaignFlowRules(
                int runId,
                List<ProbePacketPlan> packets,
                Map<String, Map<String, Edge>> adjacency
        ) {
            List<FlowRule> rules = new ArrayList<>();
            for (ProbePacketPlan pkt : packets) {
                MacAddress pktDstMac = probeDstMac(runId, pkt.packetId);
                List<String> path = pkt.devicePath;

                if (path.size() == 3) {
                    // Packet 1: ONOS -> Sc (OFPP_TABLE) -> Table 0 punt -> ONOS
                    DeviceId scId = DeviceId.deviceId(path.get(1));
                    TrafficSelector selector = DefaultTrafficSelector.builder()
                            .matchEthType(ETH_TYPE_PROBE)
                            .matchEthDst(pktDstMac)
                            .build();
                    TrafficTreatment treatment = DefaultTrafficTreatment.builder()
                            .punt()
                            .build();
                    rules.add(buildTempRule(scId, selector, treatment));
                    continue;
                }

                // Packet 2..K: path = [ONOS, w_1(Sc), w_2, ..., w_m(Sc), ONOS], m >= 3
                // 第 1 跳由 ONOS Packet-Out 直接从 w_1 的 port(w_1 -> w_2) 发出；
                // 对 idx = 2 .. m-1：包从 w_{idx-1} 进入 w_{idx}，转发往 w_{idx+1}
                //   （当 w_{idx-1} == w_{idx+1} 时，即树叶折返点，必须用 PortNumber.IN_PORT！）；
                // 对 idx = m（回到 Sc）：包从 w_{m-1} 进入 w_m(Sc)，动作 punt() 上送回 ONOS。
                int m = path.size() - 2;
                for (int idx = 2; idx <= m; idx++) {
                    String prevSw = path.get(idx - 1);
                    String curSw = path.get(idx);
                    Edge prevToCur = adjacency.get(prevSw).get(curSw);
                    if (prevToCur == null) {
                        throw new IllegalStateException("Missing link ports for " + prevSw + " -> " + curSw);
                    }
                    // prev -> cur 的 dst.port 就是 cur 上连接 prev 的入端口
                    PortNumber inPort = PortNumber.portNumber(prevToCur.portOf(curSw));

                    TrafficSelector selector = DefaultTrafficSelector.builder()
                            .matchEthType(ETH_TYPE_PROBE)
                            .matchEthDst(pktDstMac)
                            .matchInPort(inPort)
                            .build();

                    TrafficTreatment treatment;
                    if (idx == m) {
                        treatment = DefaultTrafficTreatment.builder()
                                .punt()
                                .build();
                    } else {
                        String nextSw = path.get(idx + 1);
                        Edge curToNext = adjacency.get(curSw).get(nextSw);
                        if (curToNext == null) {
                            throw new IllegalStateException("Missing link ports for " + curSw + " -> " + nextSw);
                        }
                        PortNumber rawOutPort = PortNumber.portNumber(curToNext.portOf(curSw));
                        // OpenFlow 1.3 硬约束：出端口等于入端口时必须使用保留虚端口 OFPP_IN_PORT
                        PortNumber effectiveOut = rawOutPort.equals(inPort)
                                ? PortNumber.IN_PORT
                                : rawOutPort;
                        treatment = DefaultTrafficTreatment.builder()
                                .setOutput(effectiveOut)
                                .build();
                    }
                    rules.add(buildTempRule(DeviceId.deviceId(curSw), selector, treatment));
                }
            }
            return rules;
        }

        private FlowRule buildTempRule(
                DeviceId deviceId,
                TrafficSelector selector,
                TrafficTreatment treatment
        ) {
            return DefaultFlowRule.builder()
                    .forDevice(deviceId)
                    .withSelector(selector)
                    .withTreatment(treatment)
                    .withPriority(PROBE_FLOW_PRIORITY)
                    .fromApp(appId)
                    .makeTemporary(PROBE_FLOW_HARD_TIMEOUT_SEC)
                    .build();
        }

        private void applyRulesWithBarrier(List<FlowRule> rules, boolean install) {
            if (rules == null || rules.isEmpty()) {
                return;
            }
            CompletableFuture<Boolean> done = new CompletableFuture<>();
            FlowRuleOperations.Builder opsBuilder = FlowRuleOperations.builder();
            for (FlowRule rule : rules) {
                if (install) {
                    opsBuilder.add(rule);
                } else {
                    opsBuilder.remove(rule);
                }
            }
            flowRuleService.apply(opsBuilder.build(new FlowRuleOperationsContext() {
                @Override
                public void onSuccess(FlowRuleOperations ops) {
                    done.complete(Boolean.TRUE);
                }

                @Override
                public void onError(FlowRuleOperations ops) {
                    done.complete(Boolean.FALSE);
                }
            }));
            try {
                Boolean ok = done.get(3000L, TimeUnit.MILLISECONDS);
                if (!Boolean.TRUE.equals(ok) && !install) {
                    flowRuleService.removeFlowRules(rules.toArray(new FlowRule[0]));
                }
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                if (!install) {
                    flowRuleService.removeFlowRules(rules.toArray(new FlowRule[0]));
                }
            } catch (ExecutionException | TimeoutException e) {
                if (!install) {
                    flowRuleService.removeFlowRules(rules.toArray(new FlowRule[0]));
                } else {
                    log.warn("[GwArp][{}] PROBE 流表批量下发等待超时，继续执行探测: {}", instanceId, e.toString());
                }
            }
        }

        private double sendSingleProbe(
                int runId,
                ProbePacketPlan pkt,
                int roundIdx,
                Map<String, Map<String, Edge>> adjacency,
                long timeoutMs,
                boolean strictOnTimeout
        ) {
            List<String> path = pkt.devicePath;
            DeviceId scDeviceId = DeviceId.deviceId(path.get(1));
            PortNumber outPort;
            if (path.size() == 3) {
                // Packet 1 控制信道标定：送入 Sc 的 Table 0 命中 punt 规则原路返回 ONOS
                outPort = PortNumber.TABLE;
            } else {
                String secondSwitch = path.get(2);
                Edge scToSecond = adjacency.get(path.get(1)).get(secondSwitch);
                outPort = PortNumber.portNumber(scToSecond.portOf(path.get(1)));
            }

            String key = pendingKey(runId, pkt.packetId, roundIdx);
            CompletableFuture<Long> future = new CompletableFuture<>();
            pendingFutures.put(key, future);

            try {
                byte[] payload = new byte[PROBE_PAYLOAD_BYTES];
                Ethernet frame = new Ethernet();
                frame.setSourceMACAddress(PROBE_SRC_MAC);
                frame.setDestinationMACAddress(probeDstMac(runId, pkt.packetId));
                frame.setEtherType(ETH_TYPE_PROBE);

                TrafficTreatment treatment = DefaultTrafficTreatment.builder()
                        .setOutput(outPort)
                        .build();

                final long sendNanos = System.nanoTime();
                ByteBuffer.wrap(payload)
                        .putInt(PROBE_MAGIC)
                        .putInt(runId)
                        .putInt(pkt.packetId)
                        .putInt(roundIdx)
                        .putLong(sendNanos);
                frame.setPayload(new Data(payload));

                DefaultOutboundPacket outbound = new DefaultOutboundPacket(
                        scDeviceId,
                        treatment,
                        ByteBuffer.wrap(frame.serialize())
                );
                packetService.emit(outbound);

                long recvNanos = future.get(timeoutMs, TimeUnit.MILLISECONDS);
                return Math.max(0.001, (recvNanos - sendNanos) / 1_000_000.0);
            } catch (TimeoutException e) {
                if (!strictOnTimeout) {
                    // 预热轮允许偶发慢规则未就绪，稍作等待即可
                    sleepQuietly(25L);
                    return 0.0;
                }
                throw new IllegalStateException(
                        "探测包超时未收回 (Packet " + pkt.packetId + ", round " + roundIdx
                                + ", path=" + String.join("->", pkt.displayPath)
                                + ", timeout=" + timeoutMs + "ms)"
                );
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new IllegalStateException("探测等待被中断", e);
            } catch (ExecutionException e) {
                if (e.getCause() instanceof TopologyChangedException) {
                    throw (TopologyChangedException) e.getCause();
                }
                throw new IllegalStateException("探测回收异常: " + e.getCause(), e);
            } finally {
                pendingFutures.remove(key);
            }
        }

        private MacAddress probeDstMac(int runId, int packetId) {
            byte[] mac = new byte[]{
                    0x02,
                    0x53,
                    0x59,
                    (byte) (runId & 0xff),
                    (byte) ((packetId >> 8) & 0xff),
                    (byte) (packetId & 0xff)
            };
            return MacAddress.valueOf(mac);
        }

        private String pendingKey(int runId, int packetId, int roundIdx) {
            return runId + ":" + packetId + ":" + roundIdx;
        }

        private void sleepQuietly(long ms) {
            try {
                Thread.sleep(ms);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        }
    }
}
