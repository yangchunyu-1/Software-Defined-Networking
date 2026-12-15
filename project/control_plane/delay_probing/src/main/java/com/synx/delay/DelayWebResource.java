package com.synx.delay;

import org.onosproject.rest.AbstractWebResource;

import javax.ws.rs.GET;
import javax.ws.rs.POST;
import javax.ws.rs.Path;
import javax.ws.rs.Produces;
import javax.ws.rs.QueryParam;
import javax.ws.rs.core.MediaType;
import javax.ws.rs.core.Response;

/**
 * 负责人：丙（控制平面插件与展示层）—— 北向 REST 接口。
 *
 * <p>挂载路径前缀为 /onos/delay（见 pom.xml Web-ContextPath）。
 */
@Path("")
public class DelayWebResource extends AbstractWebResource {

    /**
     * GET /onos/delay/report
     * 返回最近一轮完整探测报告 JSON（topology / plan / measurements / result），供 CLI 打印答辩三类必显信息。
     */
    @GET
    @Path("report")
    @Produces(MediaType.APPLICATION_JSON)
    public Response getProbingReport() {
        // TODO(丙) 通过 getService(DelayProbeService.class).getLatestReport() 读取报告，
        //   若为空返回 404，否则按 topology / plan / measurements / result 结构序列化为 ObjectNode 返回 200。
        throw new UnsupportedOperationException("TODO(丙): 实现 getProbingReport");
    }

    /**
     * GET /onos/delay/links
     * 返回经过平滑的全网链路时延权重 JSON，供应用平面 brain/onos_async.py::fetch_plugin_link_delays() 拉取。
     */
    @GET
    @Path("links")
    @Produces(MediaType.APPLICATION_JSON)
    public Response getWeightedLinks() {
        // TODO(丙) 通过 getService(DelayProbeService.class).getSmoothedLinkDelaysMs() 读取时延表，
        //   输出 {"links": [{"src": "of:...", "dst": "of:...", "delayMs": 5.12}, ...]}。
        throw new UnsupportedOperationException("TODO(丙): 实现 getWeightedLinks");
    }

    /**
     * POST /onos/delay/probe?sc=S3
     * 立即触发一轮真实 Packet-Out 探测并返回最新完整报告 JSON。
     */
    @POST
    @Path("probe")
    @Produces(MediaType.APPLICATION_JSON)
    public Response triggerProbe(@QueryParam("sc") String preferredSc) {
        // TODO(丙) 调用 getService(DelayProbeService.class).triggerProbeRound(preferredSc)，
        //   并将生成的 ProbingReport 序列化为与 GET /report 相同结构的 JSON 返回 200。
        throw new UnsupportedOperationException("TODO(丙): 实现 triggerProbe");
    }
}
