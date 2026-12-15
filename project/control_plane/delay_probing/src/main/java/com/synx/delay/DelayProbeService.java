package com.synx.delay;

import java.util.Map;

/**
 * OSGi 对外服务接口：供本插件的 REST 资源层（DelayWebResource）或其他 ONOS 组件消费。
 */
public interface DelayProbeService {

    /** 获取最近一次已完成的探测与时延解算报告；尚未完成任何一轮时返回 null。 */
    DelayModels.ProbingReport getLatestReport();

    /**
     * 立即触发一轮真实 Packet-Out 探测与线性方程组解算。
     *
     * @param preferredControllerSwitch 可选指定的接入交换机名（如 "S3"）；传 null 则沿用当前随机接入点 Sc
     * @return 本轮完整探测报告
     */
    DelayModels.ProbingReport triggerProbeRound(String preferredControllerSwitch);

    /** 获取经过 EWMA 平滑后的全网单条链路时延表（ms），供北向 REST 上报应用平面。 */
    Map<DelayModels.EdgeKey, Double> getSmoothedLinkDelaysMs();
}
