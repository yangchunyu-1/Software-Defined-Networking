package com.synx.gwarp;

import com.synx.gwarp.ProbeService.ProbeCampaignResult;
import org.onosproject.rest.AbstractWebResource;

import javax.ws.rs.Consumes;
import javax.ws.rs.DefaultValue;
import javax.ws.rs.GET;
import javax.ws.rs.POST;
import javax.ws.rs.Path;
import javax.ws.rs.Produces;
import javax.ws.rs.QueryParam;
import javax.ws.rs.core.MediaType;
import javax.ws.rs.core.Response;
import java.util.Map;

/**
 * 控制平面主动探测链路时延北向 REST 接口（端口 8181，路径前缀 {@code /onos/gwarp}）。
 *
 * <ul>
 *   <li>{@code GET  /onos/gwarp/status}       —— 查询插件实例、ARP 代答、需求上报与最近探测摘要</li>
 *   <li>{@code POST /onos/gwarp/probe/run}    —— 触发一轮真机 Packet-Out 主动探测并解算全网单跳时延</li>
 *   <li>{@code GET  /onos/gwarp/probe/delays} —— 拉取最近一次时延解算 JSON（含真实端口带权图 brainGraph）</li>
 *   <li>{@code GET  /onos/gwarp/probe/report} —— 拉取最近一次答辩三段式纯文本报告</li>
 * </ul>
 */
@Path("")
public class ProbeWebResource extends AbstractWebResource {

    private static final String JSON_UTF8 = MediaType.APPLICATION_JSON + "; charset=UTF-8";
    private static final String TEXT_UTF8 = MediaType.TEXT_PLAIN + "; charset=UTF-8";

    @GET
    @Path("status")
    @Produces(JSON_UTF8)
    public Response getStatus() {
        ProbeService service = get(ProbeService.class);
        return Response.ok(ProbePlannerSolver.statusToJson(service.getPluginStatus())).build();
    }

    @POST
    @Path("probe/run")
    @Consumes({MediaType.APPLICATION_JSON, MediaType.TEXT_PLAIN, MediaType.WILDCARD})
    @Produces(JSON_UTF8)
    public Response runProbe(
            @QueryParam("sc") String querySc,
            @QueryParam("seed") Integer querySeed,
            @QueryParam("rounds") @DefaultValue("0") int queryRounds,
            @QueryParam("timeoutMs") @DefaultValue("0") long queryTimeoutMs,
            String rawBody
    ) {
        try {
            Map<String, String> bodyParams = ProbePlannerSolver.parseFlatJson(rawBody);
            String sc = firstNonBlank(
                    querySc,
                    bodyParams.get("controllerSwitch"),
                    bodyParams.get("sc")
            );

            Integer seed = querySeed;
            if (seed == null && bodyParams.containsKey("seed")) {
                seed = Integer.parseInt(bodyParams.get("seed").trim());
            }

            int rounds = queryRounds > 0
                    ? queryRounds
                    : parsePositiveInt(bodyParams.get("rounds"), 5);
            long timeoutMs = queryTimeoutMs > 0
                    ? queryTimeoutMs
                    : parsePositiveLong(bodyParams.get("timeoutMs"), 800L);

            ProbeService service = get(ProbeService.class);
            ProbeCampaignResult result = service.runProbeCampaign(sc, seed, rounds, timeoutMs);
            return Response.ok(ProbePlannerSolver.toJson(result)).build();
        } catch (IllegalArgumentException e) {
            return Response.status(Response.Status.BAD_REQUEST)
                    .entity(ProbePlannerSolver.errorToJson("invalid_argument", e.getMessage()))
                    .build();
        } catch (IllegalStateException e) {
            return Response.status(Response.Status.CONFLICT)
                    .entity(ProbePlannerSolver.errorToJson("topology_or_probe_failed", e.getMessage()))
                    .build();
        } catch (RuntimeException e) {
            return Response.status(Response.Status.INTERNAL_SERVER_ERROR)
                    .entity(ProbePlannerSolver.errorToJson("internal_error", e.toString()))
                    .build();
        }
    }

    @GET
    @Path("probe/delays")
    @Produces(JSON_UTF8)
    public Response getLatestDelays() {
        ProbeService service = get(ProbeService.class);
        ProbeCampaignResult latest = service.getLatestResult();
        if (latest == null) {
            return Response.status(Response.Status.NOT_FOUND)
                    .entity(ProbePlannerSolver.errorToJson(
                            "no_probe_result",
                            "尚未执行过主动探测，请先调用 POST /onos/gwarp/probe/run"
                    ))
                    .build();
        }
        return Response.ok(ProbePlannerSolver.toJson(latest)).build();
    }

    @GET
    @Path("probe/report")
    @Produces(TEXT_UTF8)
    public Response getLatestReport() {
        ProbeService service = get(ProbeService.class);
        ProbeCampaignResult latest = service.getLatestResult();
        if (latest == null) {
            return Response.status(Response.Status.NOT_FOUND)
                    .entity("尚未执行过主动探测，请先调用 POST /onos/gwarp/probe/run\n")
                    .build();
        }
        return Response.ok(latest.formattedReport + "\n").build();
    }

    private static String firstNonBlank(String... candidates) {
        for (String c : candidates) {
            if (c != null && !c.trim().isEmpty()) {
                return c.trim();
            }
        }
        return null;
    }

    private static int parsePositiveInt(String raw, int fallback) {
        if (raw == null || raw.trim().isEmpty()) {
            return fallback;
        }
        int val = Integer.parseInt(raw.trim());
        return val > 0 ? val : fallback;
    }

    private static long parsePositiveLong(String raw, long fallback) {
        if (raw == null || raw.trim().isEmpty()) {
            return fallback;
        }
        long val = Long.parseLong(raw.trim());
        return val > 0 ? val : fallback;
    }
}
