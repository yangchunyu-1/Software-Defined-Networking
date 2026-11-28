package com.synx.gwarp;

import org.onlab.packet.ARP;
import org.onlab.packet.Ethernet;
import org.onlab.packet.Ip4Address;
import org.onlab.packet.MacAddress;
import org.onosproject.core.ApplicationId;
import org.onosproject.core.CoreService;
import org.onosproject.net.ConnectPoint;
import org.onosproject.net.flow.DefaultTrafficSelector;
import org.onosproject.net.flow.DefaultTrafficTreatment;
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

import java.nio.ByteBuffer;
import java.util.Dictionary;
import java.util.LinkedHashSet;
import java.util.Set;
import java.util.UUID;

/**
 * 网关 ARP 代答插件 —— 丙的 E4-1 / E4-2 实验载体。
 *
 * E4-1（优先级与 block）：
 *   - 用 PacketPriority.HIGH(60000) 装自己的 ARP punt，高于 core 的 40000，
 *     所以 dump-flows 里能单独看到这条规则；
 *   - 处理器用 PacketProcessor.director(tier) 注册，tier 可配置，用来做
 *     tier=0（抢在 proxyarp/fwd 前）与 tier=3（排在 fwd 后）的对照；
 *   - 命中后 emit 一个 ARP reply，再 context.block()，日志打印 block 前后 isHandled。
 *
 * E4-2（正交性）：
 *   - 只对 gatewayIps 里的 IP 代答，其余 ARP 一律放行；
 *   - 同网段主机 IP 由 proxyarp 代答、sender MAC 是主机真实 MAC，
 *     网关 IP 由本插件代答、sender MAC 固定为 gatewayMac，两者互不重叠。
 */
@Component(immediate = true, property = {
        "gatewayIps=10.0.0.254,10.0.1.254",
        "gatewayMac=00:00:00:00:00:fa",
        "processorTier=0",
})
public class GwArpComponent {

    private static final String APP_NAME = "com.synx.gwarp";
    private static final String PROP_GATEWAY_IPS = "gatewayIps";
    private static final String PROP_GATEWAY_MAC = "gatewayMac";
    private static final String PROP_PROCESSOR_TIER = "processorTier";

    private final Logger log = LoggerFactory.getLogger(getClass());

    // 每次 bundle 激活生成一个新 id：重装后若日志里同时出现两个 id，
    // 就说明旧的 processor 没被 removeProcessor 掉（E4-1 生命周期项的核心判据）
    private final String instanceId = UUID.randomUUID().toString().substring(0, 8);

    @Reference(cardinality = ReferenceCardinality.MANDATORY)
    protected CoreService coreService;

    @Reference(cardinality = ReferenceCardinality.MANDATORY)
    protected PacketService packetService;

    private ApplicationId appId;
    private TrafficSelector arpSelector;
    private InternalPacketProcessor processor;

    private final Set<String> gatewayIps = new LinkedHashSet<>();
    private MacAddress gatewayMac = MacAddress.valueOf("00:00:00:00:00:fa");
    private int processorTier = 0;

    @Activate
    protected void activate(ComponentContext context) {
        appId = coreService.registerApplication(APP_NAME);
        applyConfig(context.getProperties());

        arpSelector = DefaultTrafficSelector.builder()
                .matchEthType(Ethernet.TYPE_ARP)
                .build();

        // 上送规则：HIGH(60000) > core 的 ARP punt(40000)，便于在 dump-flows 里单独辨认
        packetService.requestPackets(arpSelector, PacketPriority.HIGH, appId);

        processor = new InternalPacketProcessor();
        packetService.addProcessor(processor, PacketProcessor.director(processorTier));

        log.info("[GwArp][{}] ACTIVE appId={} punt=eth_type=0x0806/priority={} processor=director({}) gatewayIps={} gatewayMac={}",
                instanceId, appId, PacketPriority.HIGH.priorityValue(), processorTier, gatewayIps, gatewayMac);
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
        log.info("[GwArp][{}] RECONFIG processor=director({}) gatewayIps={} gatewayMac={}",
                instanceId, processorTier, gatewayIps, gatewayMac);
    }

    @Deactivate
    protected void deactivate() {
        // 与 @Activate 严格成对：漏掉任一，重装后会出现两个处理器 / 残留 punt 规则
        if (processor != null) {
            packetService.removeProcessor(processor);
            processor = null;
        }
        if (arpSelector != null && appId != null) {
            packetService.cancelPackets(arpSelector, PacketPriority.HIGH, appId);
        }
        log.info("[GwArp][{}] DEACTIVATED processor removed, arp punt cancelled", instanceId);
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

    private class InternalPacketProcessor implements PacketProcessor {

        @Override
        public void process(PacketContext context) {
            try {
                handle(context);
            } catch (RuntimeException e) {
                // 畸形 ARP 不能把整条 packet-in 通道带下去（处理器同步跑在连接线程上）
                log.warn("[GwArp][{}] 处理异常已忽略: {}", instanceId, e.toString());
            }
        }

        private void handle(PacketContext context) {
            // 前面的处理器（proxyarp 等）已经 block 过，就不该再动这个包
            if (context.isHandled()) {
                return;
            }

            InboundPacket inPkt = context.inPacket();
            Ethernet eth = inPkt.parsed();
            if (eth == null || eth.getEtherType() != Ethernet.TYPE_ARP) {
                return;
            }
            if (!(eth.getPayload() instanceof ARP)) {
                return;
            }

            ARP arp = (ARP) eth.getPayload();
            if (arp.getOpCode() != ARP.OP_REQUEST) {
                return;
            }

            ConnectPoint cp = inPkt.receivedFrom();
            Ip4Address target = Ip4Address.valueOf(arp.getTargetProtocolAddress());

            log.info("[GwArp][{}] PACKET-IN arp.request tpa={} in={}/{} srcMac={} handled={}",
                    instanceId, target, cp.deviceId(), cp.port(), eth.getSourceMAC(), context.isHandled());

            if (!gatewayIps.contains(target.toString())) {
                log.info("[GwArp][{}] MISS tpa={} -> 放行，交给后续处理器（proxyarp / fwd）", instanceId, target);
                return;
            }

            Ethernet reply = ARP.buildArpReply(target, gatewayMac, eth);
            emit(reply, cp);
            boolean blocked = context.block();
            log.info("[GwArp][{}] HIT tpa={} reply srcMac={} out={}/{} blocked={} isHandled={}",
                    instanceId, target, gatewayMac, cp.deviceId(), cp.port(), blocked, context.isHandled());
        }
    }
}
