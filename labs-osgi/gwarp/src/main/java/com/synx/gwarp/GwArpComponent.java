package com.synx.gwarp;

import org.onlab.packet.ARP;
import org.onlab.packet.Ethernet;
import org.onlab.packet.IPv4;
import org.onlab.packet.Ip4Address;
import org.onlab.packet.IpAddress;
import org.onlab.packet.MacAddress;
import org.onosproject.core.ApplicationId;
import org.onosproject.core.CoreService;
import org.onosproject.net.ConnectPoint;
import org.onosproject.net.flow.DefaultTrafficSelector;
import org.onosproject.net.flow.DefaultTrafficTreatment;
import org.onosproject.net.flow.FlowRuleService;
import org.onosproject.net.flow.TrafficSelector;
import org.onosproject.net.flow.TrafficTreatment;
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
import java.util.Dictionary;
import java.util.LinkedHashSet;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;

/**
 * 网关 ARP 代答 + 通信需求上报插件 —— 丙的 E4-1 / E4-2 与需求上报实验载体。
 *
 * <p>两条职责，靠内部类隔开：</p>
 * <ul>
 *   <li>{@link ArpResponder}：只处理 ARP（0x0806），对 gatewayIps 代答，行为与之前完全一致；</li>
 *   <li>{@link DemandReporter}：只处理 IPv4 首包（0x0800），去重后异步 POST 给应用层大脑，
 *       由大脑算路并下发流表。它不下发任何流表，也不丢包。</li>
 * </ul>
 *
 * <p>为什么 IPv4 的 punt 用 {@link PacketPriority#REACTIVE}（priority=5）而不是 ARP 的 HIGH：
 * 大脑下发的转发流表 priority=40000，punt 规则只要低于它就只在“首包”上送；
 * 若用 CONTROL（正好 40000）会与转发流表平局，用 HIGH 会盖过转发流表导致每包上送。</p>
 */
@Component(immediate = true, property = {
        "gatewayIps=10.0.0.254,10.0.1.254",
        "gatewayMac=00:00:00:00:00:fa",
        "processorTier=0",
        // 容器 → 宿主的地址。Docker Desktop(WSL2) 下 docker0 网关 172.17.0.1 在 VM 内、
        // 到不了宿主，实测 host.docker.internal 才通（见 labs-osgi/README.md 的 R1 记录）。
        "brainUrl=http://host.docker.internal:8000",
        "demandTtlMs=3000",
        "demandEnabled=true",
})
public class GwArpComponent {

    private static final String APP_NAME = "com.synx.gwarp";
    private static final String PROP_GATEWAY_IPS = "gatewayIps";
    private static final String PROP_GATEWAY_MAC = "gatewayMac";
    private static final String PROP_PROCESSOR_TIER = "processorTier";
    private static final String PROP_BRAIN_URL = "brainUrl";
    private static final String PROP_DEMAND_TTL_MS = "demandTtlMs";
    private static final String PROP_DEMAND_ENABLED = "demandEnabled";

    /** 默认大脑地址：R1 实测可通的那一条。 */
    private static final String DEFAULT_BRAIN_URL = "http://host.docker.internal:8000";
    private static final long DEFAULT_TTL_MS = 3000L;

    private final Logger log = LoggerFactory.getLogger(getClass());

    // 每次 bundle 激活生成一个新 id：重装后若日志里同时出现两个 id，
    // 就说明旧的 processor 没被 removeProcessor 掉（E4-1 生命周期项的核心判据）
    private final String instanceId = UUID.randomUUID().toString().substring(0, 8);

    @Reference(cardinality = ReferenceCardinality.MANDATORY)
    protected CoreService coreService;

    @Reference(cardinality = ReferenceCardinality.MANDATORY)
    protected PacketService packetService;

    @Reference(cardinality = ReferenceCardinality.MANDATORY)
    protected FlowRuleService flowRuleService;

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

    /** IPv4 punt 是否已经 requestPackets，用于 @Modified 时幂等地开/关。 */
    private boolean ipRequested = false;

    /** 单线程 + 有界队列：需求是低频事件，单线程天然给 HTTP 限流，且绝不阻塞 packet-in 线程。 */
    private ThreadPoolExecutor httpPool;

    private final ArpResponder arpResponder = new ArpResponder();
    private final DemandReporter demandReporter = new DemandReporter();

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

        log.info("[GwArp][{}] ACTIVE appId={} punt=eth_type=0x0806/priority={} "
                        + "processor=director({}) gatewayIps={} gatewayMac={}",
                instanceId, appId, PacketPriority.HIGH.priorityValue(), processorTier, gatewayIps, gatewayMac);
        log.info("[GwArp][{}] DEMAND enabled={} brainUrl={} ttl={}ms ipPunt=eth_type=0x0800/priority={}",
                instanceId, demandEnabled, brainUrl, demandTtlMs, PacketPriority.REACTIVE.priorityValue());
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
                        + "demandEnabled={} brainUrl={} ttl={}ms",
                instanceId, processorTier, gatewayIps, gatewayMac, demandEnabled, brainUrl, demandTtlMs);
    }

    @Deactivate
    protected void deactivate() {
        // 与 @Activate 严格成对：漏掉任一，重装后会出现两个处理器 / 残留 punt 规则
        if (processor != null) {
            packetService.removeProcessor(processor);
            processor = null;
        }
        if (arpSelector != null && appId != null) {
            // 撤销“请求”：新上线的交换机不再被推送这条 punt 规则
            packetService.cancelPackets(arpSelector, PacketPriority.HIGH, appId);
        }
        if (ipSelector != null && appId != null && ipRequested) {
            packetService.cancelPackets(ipSelector, PacketPriority.REACTIVE, appId);
            ipRequested = false;
        }
        if (httpPool != null) {
            httpPool.shutdownNow();   // 卸载后不留线程
            httpPool = null;
        }
        if (appId != null) {
            // 清掉本应用自己下发的流表。注意：requestPackets 产生的 punt 规则归属
            // org.onosproject.core（不是本应用 appId），这条清不掉它——那只能靠上面的
            // cancelPackets，且要求交换机在线，否则 ONOS 无处下发删除。
            flowRuleService.removeFlowRulesById(appId);
        }
        log.info("[GwArp][{}] DEACTIVATED processor removed, arp/ip punt request cancelled "
                + "(punt flow is owned by core; ONOS withdraws it only when the device is online)",
                instanceId);
    }

    /**
     * 幂等地把 IPv4 punt 的订阅状态对齐到 {@code demandEnabled}。
     * 关掉时连 punt 一起撤：不订阅 = 首包根本不进控制器，比“进来了再判断”更省。
     */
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
            while (v.endsWith("/")) {          // 允许写成 ...:8000/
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
    }

    // DS 对含逗号的 property 可能解析成 String[]，两种形态都要吃下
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
     * 一个 PacketProcessor 按 etherType 分派，而不是注册两个 processor：
     * 两个 processor 会各自收到全部 Packet-In、各自判一次 isHandled，还多一处
     * addProcessor/removeProcessor 的成对关系（生命周期是最容易出错的地方）。
     */
    private class InternalPacketProcessor implements PacketProcessor {

        @Override
        public void process(PacketContext context) {
            try {
                InboundPacket inPkt = context.inPacket();
                Ethernet eth = inPkt.parsed();
                if (eth == null) {
                    return;
                }
                short type = eth.getEtherType();
                if (type == Ethernet.TYPE_ARP) {
                    arpResponder.handle(context, eth);
                } else if (type == Ethernet.TYPE_IPV4) {
                    demandReporter.handle(context, eth);
                }
            } catch (RuntimeException e) {
                // 畸形包不能把整条 packet-in 通道带下去（处理器同步跑在连接线程上）
                log.warn("[GwArp][{}] 处理异常已忽略: {}", instanceId, e.toString());
            }
        }
    }

    /** 原有 ARP 代答逻辑，行为保持不变（E4-1 / E4-2 的判据都建立在它上面）。 */
    private class ArpResponder {

        void handle(PacketContext context, Ethernet eth) {
            // 前面的处理器（proxyarp 等）已经 block 过，就不该再动这个包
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
            // block() 返回的是“调用之前是否已被拦截”，第一次调用必然 false，拿它判断成败会看错；
            // 真正的结果在 isHandled()：true 表示这个包已被本处理器接管，后续 fwd 不会再碰。
            log.info("[GwArp][{}] HIT tpa={} reply srcMac={} out={}/{} isHandled={}",
                    instanceId, target, gatewayMac, cp.deviceId(), cp.port(), context.isHandled());
        }
    }

    /**
     * 通信需求上报：IPv4 首包 →（src,dst,proto）去重 → 异步 POST 给大脑。
     *
     * <p>三条硬约束：</p>
     * <ol>
     *   <li>process() 内不做阻塞 IO —— HTTP 全部丢线程池，本方法几微秒返回；</li>
     *   <li>不调用 block() —— 这个包确实会被丢（没有流表），但丢包不是本插件的职责，
     *       抢处置权只会影响其他 app；ICMP 会重传，大脑通常在 200ms 内把流表装好；</li>
     *   <li>任何异常都不外抛 —— 降级成“本次不报”，由 3s 去重窗口兜住重传。</li>
     * </ol>
     */
    private class DemandReporter {

        /** key → 抑制截止时间（ms）。用截止时间而不是“上次时间”，失败退避与成功 TTL 共用一套判断。 */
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

            // 0.0.0.0（DHCP 发现等）和 255.255.255.255 不是“某人想和某人通信”的需求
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
                if (n % 20 == 1) {   // 限流：每 20 次打一条，避免刷屏
                    log.debug("[GwArp][{}] DEMAND-SUPPRESS key={} suppressed={}", instanceId, key, n);
                }
                return;
            }

            try {
                httpPool.execute(() -> post(key, src, dst));
            } catch (RejectedExecutionException e) {
                // 队列满：丢弃本次（C1 不允许在 packet-in 线程上等待），下个包再试
                onQueueFull();
            }
        }

        /**
         * 原子占位：同一对 IP 的并发 Packet-In 只允许一个线程把状态推进到“已排期”。
         * 用 compute 而不是 get + put，否则两个线程可能同时看到 null。
         */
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

        /** 去重键：(src,dst,proto)，两个 IP 字典序排序 ⇒ A→B 与 B→A 视为同一需求。 */
        private String pairKey(String a, String b, int proto) {
            return (a.compareTo(b) <= 0 ? a + "|" + b : b + "|" + a) + "|" + proto;
        }

        private void post(String key, String src, String dst) {
            HttpURLConnection conn = null;
            int code = -1;
            try {
                conn = (HttpURLConnection) new URL(brainUrl + "/api/route").openConnection();
                conn.setRequestMethod("POST");
                conn.setConnectTimeout(500);    // C1：连接最多 500ms，且发生在池线程上
                conn.setReadTimeout(2000);
                conn.setDoOutput(true);
                conn.setRequestProperty("Content-Type", "application/json");
                // both=true 必带：不带则只装单向流表，回程不通（C6）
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
                // C5：绝不外抛，也不让异常冒到 OSGi 组件生命周期里
                onFailure(key, e.getClass().getSimpleName() + ":" + e.getMessage());
            } finally {
                if (conn != null) {
                    conn.disconnect();
                }
            }
        }

        /**
         * 失败退避：拉长抑制截止时间，避免“大脑没起”时每个包都发一次 HTTP。
         * 404 是大脑说“这台主机我还没学到”，退避短一点，pingall 之后能自愈。
         */
        private void onFailure(String key, String why) {
            long n = failed.incrementAndGet();
            long backoff = why.startsWith("http=404") ? 3000L : 2000L;
            long now = System.currentTimeMillis();
            suppressUntil.put(key, now + Math.max(backoff, demandTtlMs));

            // 日志限流：大脑整个没起时，每包一条会刷屏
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

        /** 每 1000 次上报清一次过期键，防止 map 无界增长。 */
        private void maybeCleanup(long now) {
            if (now - lastCleanupAt < 60_000L) {
                return;
            }
            lastCleanupAt = now;
            long stale = now - 10 * demandTtlMs;
            suppressUntil.entrySet().removeIf(e -> e.getValue() < stale);
        }
    }
}
