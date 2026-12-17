/**
 * SDN 前端主交互控制器：
 * - 拓扑生成与拖拽布局
 * - 手动指定 ONOS 接入交换机 (Sc)
 * - 点击两交换机添加链路 / 选中链路删除（删除后自动或提示重新 ProbeMeasurer 探测）
 * - ProbeMeasurer 主动发包探测、单包回放与最小二乘时延解算
 * - 应用平面 Dijkstra 最短路径规划与沿最短路发包数据流动画
 * - 支持「离线仿真模式」与「真机 ONOS 桥接模式」无缝切换
 */

(() => {
  const E = window.SDNEngine;
  const SVG_NS = "http://www.w3.org/2000/svg";

  // ------------------------------------------------------------------ 全局状态
  const state = {
    mode: "sim", // "sim" | "onos"
    tool: "select", // "select" | "addLink" | "delLink" | "pickSc"
    switches: [],
    edges: [], // [[u, v], ...]
    adjacency: {},
    controllerSwitch: null,
    seed: null,
    trueLinkDelaysMs: {}, // 仿真模式下存在真值；真机模式可为空
    trueCtrlDelayMs: null,

    positions: {}, // { S1: {x, y}, ... }
    onosPos: { x: 480, y: 42 },

    // 交互选择状态
    selectedEdgeKey: null,
    addLinkFirstNode: null,
    draggingNode: null,
    dragMoved: false,

    // ProbeMeasurer 探测结果
    probeValid: false,
    probePlan: null,
    probeMeasurements: [],
    probeResult: null, // { estimatedCtrlDelayMs, estimatedLinkDelaysMs, matrixRank, numUnknowns, maxResidualMs }
    activeProbePacketId: null,

    // 应用平面 Dijkstra 路由结果
    delayRoute: null, // { path, cost, outPorts, hops }
    hopRoute: null,   // { path, cost, outPorts, hops, actualDelayMs }
    routeValid: false,

    // 动画状态
    animCancelToken: 0,
    packetFlowLog: [],
  };

  // ------------------------------------------------------------------ DOM 引用
  const $ = (id) => document.getElementById(id);
  const el = {
    btnModeSim: $("btnModeSim"),
    btnModeOnos: $("btnModeOnos"),
    simTopoControls: $("simTopoControls"),
    onosConfigBox: $("onosConfigBox"),

    dotConn: $("dotConn"),
    statConn: $("statConn"),
    statSw: $("statSw"),
    statEdge: $("statEdge"),
    statSc: $("statSc"),
    dotProbe: $("dotProbe"),
    statProbe: $("statProbe"),

    inputSwitches: $("inputSwitches"),
    inputExtraProb: $("inputExtraProb"),
    inputSeed: $("inputSeed"),
    btnGenTopo: $("btnGenTopo"),

    inputOnosUrl: $("inputOnosUrl"),
    inputOnosUser: $("inputOnosUser"),
    inputOnosPass: $("inputOnosPass"),
    btnFetchOnosTopo: $("btnFetchOnosTopo"),

    selectSc: $("selectSc"),
    btnPickScMode: $("btnPickScMode"),

    inputNewLinkDelay: $("inputNewLinkDelay"),
    btnSidebarAddLink: $("btnSidebarAddLink"),
    btnSidebarDelLink: $("btnSidebarDelLink"),
    chkAutoReprobe: $("chkAutoReprobe"),
    editHint: $("editHint"),

    inputRounds: $("inputRounds"),
    inputJitter: $("inputJitter"),
    btnRunProbe: $("btnRunProbe"),
    probeHint: $("probeHint"),

    selectSrc: $("selectSrc"),
    selectDst: $("selectDst"),
    btnPlanRoute: $("btnPlanRoute"),
    btnSendPacket: $("btnSendPacket"),
    chkShowHopRoute: $("chkShowHopRoute"),
    routeHint: $("routeHint"),

    toolSelect: $("toolSelect"),
    toolAddLink: $("toolAddLink"),
    toolDelLink: $("toolDelLink"),
    toolPickSc: $("toolPickSc"),
    btnDeleteSelected: $("btnDeleteSelected"),
    btnRelayout: $("btnRelayout"),
    toolbarPrompt: $("toolbarPrompt"),
    canvasBanner: $("canvasBanner"),

    svg: $("topoSvg"),
    layerCtrl: $("layerCtrl"),
    layerEdges: $("layerEdges"),
    layerFlow: $("layerFlow"),
    layerNodes: $("layerNodes"),
    layerPackets: $("layerPackets"),

    cliPreview: $("cliPreview"),
    btnCopyCli: $("btnCopyCli"),

    routeSummaryBox: $("routeSummaryBox"),
    btnReplayPacket: $("btnReplayPacket"),
    flowTableBody: $("flowTableBody"),

    mTotalPkts: $("mTotalPkts"),
    mCtrlDelay: $("mCtrlDelay"),
    mRank: $("mRank"),
    mResidual: $("mResidual"),
    probeTableBody: $("probeTableBody"),
    linkTableBody: $("linkTableBody"),

    logList: $("logList"),
    btnClearLogs: $("btnClearLogs"),
  };

  // ------------------------------------------------------------------ 工具与日志
  function addLog(msg, level = "info") {
    const li = document.createElement("li");
    li.className = level;
    const now = new Date();
    const ts = [now.getHours(), now.getMinutes(), now.getSeconds()]
      .map((n) => String(n).padStart(2, "0"))
      .join(":");
    li.textContent = `[${ts}] ${msg}`;
    el.logList.prepend(li);
    while (el.logList.children.length > 80) {
      el.logList.removeChild(el.logList.lastChild);
    }
  }

  let bannerTimer = null;
  function showBanner(text, kind = "info", durationMs = 3600) {
    el.canvasBanner.textContent = text;
    el.canvasBanner.className = `canvas-banner ${kind}`;
    clearTimeout(bannerTimer);
    if (durationMs > 0) {
      bannerTimer = setTimeout(() => {
        el.canvasBanner.classList.add("hidden");
      }, durationMs);
    }
  }

  function svgEl(tag, attrs = {}) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) {
      node.setAttribute(k, String(v));
    }
    return node;
  }

  function switchTab(tabId) {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tab === tabId);
    });
    document.querySelectorAll(".tab-pane").forEach((pane) => {
      pane.classList.toggle("active", pane.id === tabId);
    });
  }

  // ------------------------------------------------------------------ 交互模式切换
  function setTool(tool) {
    state.tool = tool;
    state.addLinkFirstNode = null;
    if (tool !== "select") state.selectedEdgeKey = null;

    el.toolSelect.className = "tool-btn" + (tool === "select" ? " active" : "");
    el.toolAddLink.className = "tool-btn" + (tool === "addLink" ? " active-add" : "");
    el.toolDelLink.className = "tool-btn" + (tool === "delLink" ? " active-del" : "");
    el.toolPickSc.className = "tool-btn" + (tool === "pickSc" ? " active-sc" : "");

    const prompts = {
      select: "拖拽节点调整布局；点击链路可选中删除（支持 Delete 键）",
      addLink: "添加链路模式：请依次点击两台交换机以创建新链路",
      delLink: "删除链路模式：直接点击拓扑图上的任意链路即可删除",
      pickSc: "指定 ONOS 接入点模式：请点击拓扑图上的任意交换机作为 Sc",
    };
    el.toolbarPrompt.textContent = prompts[tool];
    renderAll();
  }

  function setMode(mode) {
    state.mode = mode;
    el.btnModeSim.classList.toggle("active", mode === "sim");
    el.btnModeOnos.classList.toggle("active", mode === "onos");
    el.simTopoControls.style.display = mode === "sim" ? "block" : "none";
    el.onosConfigBox.classList.toggle("hidden", mode !== "onos");
    addLog(mode === "sim" ? "已切换至「离线仿真模式」" : "已切换至「真机 ONOS 桥接模式」", "info");
    updateCliPreview();
  }

  // ------------------------------------------------------------------ 拓扑状态管理
  function invalidateProbeAndRoute(reason) {
    state.probeValid = false;
    state.activeProbePacketId = null;
    state.delayRoute = null;
    state.hopRoute = null;
    state.routeValid = false;
    state.animCancelToken++;
    el.layerPackets.innerHTML = "";
    el.layerFlow.innerHTML = "";
    el.btnSendPacket.disabled = true;
    el.btnReplayPacket.disabled = true;

    if (reason) {
      el.probeHint.textContent = `${reason}，需要重新执行 ProbeMeasurer 探测时延。`;
      el.probeHint.className = "hint warn-text";
    }
  }

  function populateSwitchSelects() {
    const prevSc = state.controllerSwitch;
    const prevSrc = el.selectSrc.value;
    const prevDst = el.selectDst.value;

    const makeOptions = (select, preferred, fallbackIdx) => {
      select.innerHTML = "";
      state.switches.forEach((s) => {
        const opt = document.createElement("option");
        opt.value = s;
        opt.textContent = s;
        select.appendChild(opt);
      });
      if (preferred && state.switches.includes(preferred)) {
        select.value = preferred;
      } else if (state.switches.length > 0) {
        select.value = state.switches[Math.min(fallbackIdx, state.switches.length - 1)];
      }
    };

    makeOptions(el.selectSc, prevSc, 0);
    makeOptions(el.selectSrc, prevSrc, 0);
    makeOptions(el.selectDst, prevDst, Math.max(0, state.switches.length - 1));
    if (el.selectSrc.value === el.selectDst.value && state.switches.length >= 2) {
      el.selectDst.value = state.switches[state.switches.length - 1];
    }
  }

  function handleGenerateRandomTopology() {
    const n = parseInt(el.inputSwitches.value, 10);
    if (isNaN(n) || n < 3 || n > 30) {
      showBanner("交换机数量 n 请输入 3 ~ 30 之间的整数", "warn");
      return;
    }
    const extraProb = parseFloat(el.inputExtraProb.value);
    const seedVal = el.inputSeed.value.trim();
    const topo = E.generateRandomTopology({
      numSwitches: n,
      extraEdgeProb: isNaN(extraProb) ? 0.18 : extraProb,
      seed: seedVal === "" ? null : parseInt(seedVal, 10),
    });

    state.switches = topo.switches;
    state.edges = topo.edges;
    state.adjacency = topo.adjacency;
    state.controllerSwitch = topo.controllerSwitch;
    state.trueLinkDelaysMs = topo.trueLinkDelaysMs;
    state.trueCtrlDelayMs = topo.trueCtrlDelayMs;
    state.seed = topo.seed;
    state.selectedEdgeKey = null;
    state.addLinkFirstNode = null;
    state.probePlan = null;
    state.probeMeasurements = [];
    state.probeResult = null;
    state.positions = E.computeGraphLayout(state.switches, state.edges, 960, 620);

    invalidateProbeAndRoute("新拓扑已生成");
    populateSwitchSelects();
    addLog(
      `生成随机拓扑成功：${state.switches.length} 台交换机, ${state.edges.length} 条链路, 默认 ONOS 接入点 ${state.controllerSwitch} (seed=${state.seed})`,
      "ok"
    );
    showBanner(`已生成 ${state.switches.length} 台交换机、${state.edges.length} 条链路的随机拓扑`, "ok");
    renderAll();
  }

  function setControllerSwitch(sw) {
    if (!state.switches.includes(sw)) return;
    if (state.controllerSwitch === sw) return;
    state.controllerSwitch = sw;
    el.selectSc.value = sw;
    invalidateProbeAndRoute(`ONOS 接入交换机已切换为 ${sw}`);
    addLog(`手动指定 ONOS 接入交换机 Sc = ${sw}，请重新探测时延`, "warn");
    showBanner(`ONOS 已接入 ${sw}，请点击 ProbeMeasurer 重新探测`, "warn");
    renderAll();
  }

  function addLinkBetween(u, v) {
    if (u === v) return;
    const ek = E.edgeKey(u, v);
    if (state.edges.some(([a, b]) => E.edgeKey(a, b) === ek)) {
      showBanner(`链路 ${ek} 已存在，无需重复添加`, "warn");
      return;
    }

    const customDelay = parseFloat(el.inputNewLinkDelay.value);
    const delayMs = !isNaN(customDelay) && customDelay > 0
      ? Math.round(customDelay * 100) / 100
      : Math.round((2 + Math.random() * 18) * 100) / 100;

    state.edges.push(E.normalizeEdge(u, v));
    state.edges.sort((a, b) => E.compareSwitches(a[0], b[0]) || E.compareSwitches(a[1], b[1]));
    state.adjacency = E.buildAdjacency(state.switches, state.edges);
    state.trueLinkDelaysMs[ek] = delayMs;

    invalidateProbeAndRoute(`新增链路 ${ek} (物理时延 ${delayMs} ms)`);
    addLog(`手动添加链路 ${ek} (TCLink 设定时延 ${delayMs} ms)`, "ok");
    showBanner(`已添加链路 ${ek} (${delayMs} ms)，请重新探测时延`, "ok");
    renderAll();
  }

  async function deleteLinkByKey(ek) {
    const idx = state.edges.findIndex(([a, b]) => E.edgeKey(a, b) === ek);
    if (idx === -1) return;

    state.edges.splice(idx, 1);
    delete state.trueLinkDelaysMs[ek];
    state.adjacency = E.buildAdjacency(state.switches, state.edges);
    if (state.selectedEdgeKey === ek) state.selectedEdgeKey = null;

    const conn = E.checkConnectivity(state.switches, state.adjacency, state.controllerSwitch);
    invalidateProbeAndRoute(`链路 ${ek} 已删除`);

    if (!conn.connected) {
      addLog(`删除链路 ${ek} 后拓扑不连通（孤立节点: ${conn.unreachable.join(", ")}），请先补边`, "err");
      showBanner(`链路 ${ek} 已删除，但拓扑已不连通！请点击「添加链路」补边后再探测`, "warn", 5000);
      renderAll();
      return;
    }

    addLog(`已删除链路 ${ek}，原时延数据失效（拓扑版本变更）`, "warn");
    renderAll();

    if (el.chkAutoReprobe.checked) {
      showBanner(`链路 ${ek} 已删除 → 自动触发 ProbeMeasurer 重新探测时延...`, "warn", 2500);
      await runProbeMeasurer(true);
    } else {
      showBanner(`链路 ${ek} 已删除，请点击「执行 ProbeMeasurer 发包探测时延」重新测算`, "warn", 4500);
    }
  }

  // ------------------------------------------------------------------ ProbeMeasurer 探测
  async function runProbeMeasurer(isAuto = false) {
    const conn = E.checkConnectivity(state.switches, state.adjacency, state.controllerSwitch);
    if (!conn.connected) {
      showBanner(`拓扑不连通（不可达: ${conn.unreachable.join(", ")}），无法进行 ProbeMeasurer 探测`, "warn", 4500);
      addLog("ProbeMeasurer 中止：当前拓扑不连通", "err");
      return;
    }

    const rounds = Math.max(1, parseInt(el.inputRounds.value, 10) || 5);
    const jitter = Math.max(0, parseFloat(el.inputJitter.value) || 0);

    if (state.mode === "onos") {
      await runRealOnosProbe(rounds);
      return;
    }

    try {
      const plan = E.planProbingPaths(state.switches, state.edges, state.adjacency, state.controllerSwitch);
      const measurements = E.simulateProbeRtts(plan, state.trueLinkDelaysMs, state.trueCtrlDelayMs, {
        jitterStdMs: jitter,
        rounds,
      });
      const result = E.solveLinkDelays(state.edges, plan, measurements);

      state.probePlan = plan;
      state.probeMeasurements = measurements;
      state.probeResult = result;
      state.probeValid = true;
      state.activeProbePacketId = null;

      el.probeHint.textContent = `探测完成：共发 ${plan.totalPackets} 包，矩阵满秩 ${result.matrixRank}/${result.numUnknowns}，最大残差 ${result.maxResidualMs} ms。`;
      el.probeHint.className = "hint";

      addLog(
        `${isAuto ? "[自动重测] " : ""}ProbeMeasurer 探测完成：Sc=${state.controllerSwitch}, 发包 K=${plan.totalPackets}, d_ctrl=${result.estimatedCtrlDelayMs} ms, rank=${result.matrixRank}/${result.numUnknowns}`,
        "ok"
      );
      showBanner(`ProbeMeasurer 探测完成：发送 ${plan.totalPackets} 个探测包，已解算全网 ${state.edges.length} 条链路时延`, "ok");

      renderAll();
      // 短暂播放探测脉冲（以第一个非树边或最后一个树边包示意）
      if (plan.packets.length > 1) {
        const samplePkt = plan.packets[plan.packets.length - 1];
        animatePathPacket(samplePkt.path, { color: "#38bdf8", speedMsPerHop: 160, isProbe: true });
      }
      switchTab("tabProbes");
    } catch (err) {
      addLog(`ProbeMeasurer 探测失败: ${err.message}`, "err");
      showBanner(`探测失败: ${err.message}`, "warn", 4500);
    }
  }

  // ------------------------------------------------------------------ 真机 ONOS 桥接接口
  async function fetchRealOnosTopology() {
    const payload = {
      onosUrl: el.inputOnosUrl.value.trim(),
      user: el.inputOnosUser.value.trim(),
      password: el.inputOnosPass.value,
    };
    try {
      addLog(`正在从 ${payload.onosUrl} 拉取真实 ONOS 在线拓扑...`, "info");
      const resp = await fetch("/api/onos/topology", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) throw new Error(data.error || `HTTP ${resp.status}`);

      state.switches = data.switches;
      state.edges = data.edges;
      state.adjacency = E.buildAdjacency(state.switches, state.edges);
      state.controllerSwitch = state.switches[0] || null;
      state.trueLinkDelaysMs = {};
      state.trueCtrlDelayMs = null;
      state.positions = E.computeGraphLayout(state.switches, state.edges, 960, 620);

      invalidateProbeAndRoute("已同步真实 ONOS 拓扑");
      populateSwitchSelects();
      addLog(`拉取 ONOS 真机拓扑成功：${state.switches.length} 台交换机, ${state.edges.length} 条链路`, "ok");
      showBanner(`已加载真机 ONOS 拓扑（${state.switches.length} 台交换机）`, "ok");
      renderAll();
    } catch (err) {
      addLog(`拉取 ONOS 拓扑失败: ${err.message}`, "err");
      showBanner(`连接 ONOS 失败：请确认已运行 python3 project/frontend/server.py 且 ONOS 在线`, "warn", 5000);
    }
  }

  async function runRealOnosProbe(rounds) {
    const payload = {
      onosUrl: el.inputOnosUrl.value.trim(),
      user: el.inputOnosUser.value.trim(),
      password: el.inputOnosPass.value,
      controllerSwitch: state.controllerSwitch,
      rounds,
    };
    try {
      addLog(`向真实 ONOS 发送 POST /onos/gwarp/probe/run (Sc=${state.controllerSwitch}, rounds=${rounds})...`, "info");
      showBanner("正在真机 ONOS 上执行 Packet-Out 主动探测，请稍候...", "info", 0);

      const resp = await fetch("/api/onos/probe", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) throw new Error(data.error || `HTTP ${resp.status}`);

      // 同步真机返回的最新拓扑与探测结果
      state.switches = data.switches;
      state.edges = data.edges;
      state.adjacency = E.buildAdjacency(state.switches, state.edges);
      state.controllerSwitch = data.controllerSwitch;
      if (!state.positions || Object.keys(state.positions).length !== state.switches.length) {
        state.positions = E.computeGraphLayout(state.switches, state.edges, 960, 620);
      }
      populateSwitchSelects();

      state.probePlan = {
        controllerSwitch: data.controllerSwitch,
        totalPackets: data.measurements.length,
        packets: data.measurements.map((m) => ({
          packetId: m.packetId,
          category: m.category,
          targetEdge: m.targetEdge,
          path: m.path,
        })),
        treeEdges: [],
        chordEdges: [],
      };
      state.probeMeasurements = data.measurements;
      state.probeResult = data.result;
      state.probeValid = true;

      addLog(`真机 ProbeMeasurer 探测完成：发包 ${data.measurements.length} 个，耗时 ${data.durationMs || 0} ms`, "ok");
      showBanner(`真机 ONOS 探测完成：已解算 ${state.edges.length} 条链路时延`, "ok");
      renderAll();
      switchTab("tabProbes");
    } catch (err) {
      addLog(`真机 ONOS 探测失败: ${err.message}`, "err");
      showBanner(`真机探测失败: ${err.message}`, "warn", 5000);
    }
  }

  // ------------------------------------------------------------------ 应用平面 Dijkstra 与发包
  function planDijkstraRoute() {
    if (!state.probeValid || !state.probeResult) {
      showBanner("请先执行 ProbeMeasurer 主动探测获取各链路时延！", "warn", 4000);
      return;
    }

    const src = el.selectSrc.value;
    const dst = el.selectDst.value;
    if (!src || !dst || src === dst) {
      showBanner("请选择不同的源交换机和目的交换机", "warn");
      return;
    }

    const delays = state.probeResult.estimatedLinkDelaysMs;
    const delayGraph = E.buildBrainGraph(state.switches, state.adjacency, delays);
    const hopGraph = E.buildBrainGraph(state.switches, state.adjacency, null);

    const delayRes = E.dijkstra(delayGraph, src, dst);
    const hopRes = E.dijkstra(hopGraph, src, dst);

    if (!delayRes || !hopRes) {
      showBanner(`无法从 ${src} 到达 ${dst}（网络不连通）`, "warn");
      return;
    }

    // 计算最少跳数路径的实际总时延，便于对比
    let hopActualDelay = 0;
    for (let i = 0; i < hopRes.path.length - 1; i++) {
      hopActualDelay += delays[E.edgeKey(hopRes.path[i], hopRes.path[i + 1])] || 0;
    }
    hopRes.actualDelayMs = Math.round(hopActualDelay * 1000) / 1000;

    state.delayRoute = delayRes;
    state.hopRoute = hopRes;
    state.routeValid = true;
    state.activeProbePacketId = null;

    el.btnSendPacket.disabled = false;
    el.btnReplayPacket.disabled = false;

    const saved = Math.max(0, Math.round((hopRes.actualDelayMs - delayRes.cost) * 1000) / 1000);
    const pct = hopRes.actualDelayMs > 0 ? ((saved / hopRes.actualDelayMs) * 100).toFixed(1) : "0.0";
    el.routeHint.textContent = `已规划最优路径：${delayRes.path.join(" → ")}（总时延 ${delayRes.cost} ms，比最少跳数省 ${saved} ms）。`;

    addLog(
      `Dijkstra 规划完成 (${src} -> ${dst})：最小时延路 ${delayRes.path.join(" -> ")} (${delayRes.cost} ms) | 最少跳数路 ${hopRes.path.join(" -> ")} (${hopRes.actualDelayMs} ms, 降低 ${pct}%)`,
      "ok"
    );
    showBanner(`Dijkstra 最短路径已规划：${delayRes.path.join(" → ")} (${delayRes.cost} ms)`, "ok");

    renderAll();
    renderFlowTable([]); // 清空旧发包记录，等待发包
    switchTab("tabFlow");
  }

  function sendPacketAlongShortestPath() {
    if (!state.routeValid || !state.delayRoute) {
      showBanner("请先执行 Dijkstra 最短路径规划", "warn");
      return;
    }

    const hops = state.delayRoute.hops;
    const path = state.delayRoute.path;
    addLog(`沿最短路径发包：${path[0]} -> ${path[path.length - 1]}（共 ${hops.length} 跳，预计总时延 ${state.delayRoute.cost} ms）`, "info");
    showBanner(`数据包发送中：${path.join(" → ")}`, "info", 2800);
    switchTab("tabFlow");

    const traced = [];
    renderFlowTable(traced);

    animatePathPacket(path, {
      color: "#f59e0b",
      speedMsPerHop: 520,
      isProbe: false,
      onHopArrive(hopIndex) {
        if (hopIndex >= 0 && hopIndex < hops.length) {
          traced.push(hops[hopIndex]);
          renderFlowTable(traced);
        }
      },
      onComplete() {
        showBanner(`数据包已抵达目的交换机 ${path[path.length - 1]}！端到端总时延 ${state.delayRoute.cost} ms`, "ok", 4000);
        addLog(`数据包抵达 ${path[path.length - 1]}，累计时延 ${state.delayRoute.cost} ms`, "ok");
      },
    });
  }

  // ------------------------------------------------------------------ 数据包沿路径动画引擎
  function getNodePos(name) {
    if (name === E.CONTROL_NODE) return state.onosPos;
    return state.positions[name] || { x: 480, y: 310 };
  }

  function animatePathPacket(nodeSequence, { color = "#f59e0b", speedMsPerHop = 480, isProbe = false, onHopArrive = null, onComplete = null } = {}) {
    if (!nodeSequence || nodeSequence.length < 2) return;
    const myToken = ++state.animCancelToken;
    el.layerPackets.innerHTML = "";

    // 外圈光晕 + 内核数据包圆点
    const group = svgEl("g");
    const halo = svgEl("circle", { r: 12, fill: color, opacity: 0.28, filter: "url(#glowPacket)" });
    const dot = svgEl("circle", { r: 6.5, fill: "#fff", stroke: color, "stroke-width": 3 });
    const label = svgEl("text", {
      y: -14,
      fill: "#fef08a",
      "font-size": 10,
      "font-weight": 700,
      "text-anchor": "middle",
    });
    label.textContent = isProbe ? "0x88b5" : "DATA";
    group.append(halo, dot, label);
    el.layerPackets.appendChild(group);

    let segIndex = 0;
    let segStart = performance.now();

    function highlightSwitch(swName) {
      document.querySelectorAll(".switch-node.packet-hit").forEach((n) => n.classList.remove("packet-hit"));
      const elNode = document.querySelector(`.switch-node[data-sw="${swName}"]`);
      if (elNode) elNode.classList.add("packet-hit");
    }

    highlightSwitch(nodeSequence[0]);

    function step(now) {
      if (myToken !== state.animCancelToken) return;
      const fromPos = getNodePos(nodeSequence[segIndex]);
      const toPos = getNodePos(nodeSequence[segIndex + 1]);
      const t = Math.min(1, (now - segStart) / speedMsPerHop);
      // 平滑缓动
      const ease = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
      const x = fromPos.x + (toPos.x - fromPos.x) * ease;
      const y = fromPos.y + (toPos.y - fromPos.y) * ease;
      group.setAttribute("transform", `translate(${x.toFixed(1)}, ${y.toFixed(1)})`);

      if (t >= 1) {
        highlightSwitch(nodeSequence[segIndex + 1]);
        if (onHopArrive) onHopArrive(segIndex);
        segIndex++;
        segStart = now;
        if (segIndex >= nodeSequence.length - 1) {
          setTimeout(() => {
            if (myToken === state.animCancelToken) {
              document.querySelectorAll(".switch-node.packet-hit").forEach((n) => n.classList.remove("packet-hit"));
            }
          }, 600);
          if (onComplete) onComplete();
          return;
        }
      }
      requestAnimationFrame(step);
    }

    requestAnimationFrame(step);
  }

  // ------------------------------------------------------------------ 视图渲染
  function renderAll() {
    renderHeaderStats();
    renderSvgTopology();
    renderProbeTable();
    renderLinkTable();
    renderRouteSummary();
    updateCliPreview();
  }

  function renderHeaderStats() {
    const conn = E.checkConnectivity(state.switches, state.adjacency, state.controllerSwitch);
    el.statSw.textContent = state.switches.length;
    el.statEdge.textContent = state.edges.length;
    el.statSc.textContent = state.controllerSwitch || "—";

    el.dotConn.className = "dot " + (conn.connected ? "ok" : "bad");
    el.statConn.textContent = conn.connected ? "连通" : `断连 (${conn.unreachable.length})`;

    el.dotProbe.className = "dot " + (state.probeValid ? "ok" : "warn");
    el.statProbe.textContent = state.probeValid ? "已解算" : "需探测";

    el.btnDeleteSelected.style.display = state.selectedEdgeKey ? "inline-flex" : "none";
  }

  function buildEdgeSetFromPath(path) {
    const set = new Set();
    if (!path) return set;
    for (let i = 0; i < path.length - 1; i++) {
      if (path[i] === E.CONTROL_NODE || path[i + 1] === E.CONTROL_NODE) continue;
      set.add(E.edgeKey(path[i], path[i + 1]));
    }
    return set;
  }

  function renderSvgTopology() {
    el.layerCtrl.innerHTML = "";
    el.layerEdges.innerHTML = "";
    el.layerFlow.innerHTML = "";
    el.layerNodes.innerHTML = "";

    const delayRouteEdges = state.routeValid ? buildEdgeSetFromPath(state.delayRoute?.path) : new Set();
    const hopRouteEdges = state.routeValid && el.chkShowHopRoute.checked ? buildEdgeSetFromPath(state.hopRoute?.path) : new Set();
    const activeProbePkt = state.probeMeasurements.find((m) => m.packetId === state.activeProbePacketId);
    const probeEdges = activeProbePkt ? buildEdgeSetFromPath(activeProbePkt.path) : new Set();
    const treeEdges = new Set((state.probePlan?.treeEdges || []).map(([a, b]) => E.edgeKey(a, b)));

    // 1) ONOS 控制器节点与接入信道连线
    if (state.controllerSwitch && state.positions[state.controllerSwitch]) {
      const scPos = state.positions[state.controllerSwitch];
      // 把 ONOS 放在顶部中间偏近 Sc 的位置
      state.onosPos = { x: Math.max(120, Math.min(840, scPos.x * 0.45 + 480 * 0.55)), y: 40 };

      const ctrlLine = svgEl("line", {
        x1: state.onosPos.x,
        y1: state.onosPos.y + 20,
        x2: scPos.x,
        y2: scPos.y,
        class: "ctrl-link",
      });
      el.layerCtrl.appendChild(ctrlLine);

      // 控制信道时延标注
      const mx = (state.onosPos.x + scPos.x) / 2;
      const my = (state.onosPos.y + 20 + scPos.y) / 2;
      const ctrlText = state.probeValid && state.probeResult
        ? `d_ctrl = ${state.probeResult.estimatedCtrlDelayMs} ms`
        : "OpenFlow 1.3";
      const bgW = Math.max(76, ctrlText.length * 6.4);
      el.layerCtrl.appendChild(svgEl("rect", {
        x: mx - bgW / 2,
        y: my - 9,
        width: bgW,
        height: 18,
        class: "edge-label-bg",
        stroke: "#6d28d9",
      }));
      const t = svgEl("text", { x: mx, y: my, class: "edge-label", fill: "#ddd6fe" });
      t.textContent = ctrlText;
      el.layerCtrl.appendChild(t);
    }

    const onosG = svgEl("g", { transform: `translate(${state.onosPos.x}, ${state.onosPos.y})` });
    onosG.appendChild(svgEl("rect", { x: -64, y: -22, width: 128, height: 42, class: "onos-box" }));
    const onosTitle = svgEl("text", { y: -4, class: "onos-title" });
    onosTitle.textContent = "ONOS Controller";
    const onosSub = svgEl("text", { y: 12, class: "onos-sub" });
    onosSub.textContent = state.controllerSwitch ? `Sc = ${state.controllerSwitch}` : "未接入";
    onosG.append(onosTitle, onosSub);
    el.layerCtrl.appendChild(onosG);

    // 2) 物理链路
    for (const [u, v] of state.edges) {
      const p1 = state.positions[u];
      const p2 = state.positions[v];
      if (!p1 || !p2) continue;

      const ek = E.edgeKey(u, v);
      const classes = ["edge-group"];
      if (treeEdges.has(ek)) classes.push("tree-edge");
      if (state.selectedEdgeKey === ek) classes.push("selected");
      if (probeEdges.has(ek)) classes.push("probe-active");
      if (hopRouteEdges.has(ek) && !delayRouteEdges.has(ek)) classes.push("hop-route");
      if (delayRouteEdges.has(ek)) classes.push("delay-route");
      if (!state.probeValid) classes.push("stale");

      const g = svgEl("g", { class: classes.join(" "), "data-edge": ek });

      const hit = svgEl("line", { x1: p1.x, y1: p1.y, x2: p2.x, y2: p2.y, class: "edge-hit" });
      const line = svgEl("line", { x1: p1.x, y1: p1.y, x2: p2.x, y2: p2.y, class: "edge-line" });

      hit.addEventListener("click", (ev) => {
        ev.stopPropagation();
        if (state.tool === "delLink") {
          deleteLinkByKey(ek);
        } else {
          state.selectedEdgeKey = state.selectedEdgeKey === ek ? null : ek;
          renderHeaderStats();
          renderSvgTopology();
          renderLinkTable();
        }
      });

      const mx = (p1.x + p2.x) / 2;
      const my = (p1.y + p2.y) / 2;

      let labelText = "待探测";
      if (state.probeValid && state.probeResult?.estimatedLinkDelaysMs?.[ek] !== undefined) {
        labelText = `${state.probeResult.estimatedLinkDelaysMs[ek].toFixed(2)}ms`;
      } else if (state.mode === "sim" && state.trueLinkDelaysMs[ek] !== undefined) {
        labelText = `? (${state.trueLinkDelaysMs[ek]}ms)`;
      }

      const w = Math.max(46, labelText.length * 6.2);
      const rect = svgEl("rect", { x: mx - w / 2, y: my - 9, width: w, height: 18, class: "edge-label-bg" });
      const text = svgEl("text", { x: mx, y: my, class: "edge-label" });
      text.textContent = labelText;

      g.append(hit, line, rect, text);
      el.layerEdges.appendChild(g);
    }

    // 3) 若存在 Dijkstra 最短路径，绘制方向流动虚线层
    if (state.routeValid && state.delayRoute?.path?.length >= 2) {
      const pts = state.delayRoute.path.map((sw) => `${state.positions[sw].x},${state.positions[sw].y}`).join(" ");
      const poly = svgEl("polyline", {
        points: pts,
        class: "edge-flow-overlay",
        "marker-mid": "url(#arrowRoute)",
      });
      el.layerFlow.appendChild(poly);
    }

    // 4) 交换机节点
    const routeSrc = state.routeValid ? state.delayRoute?.path?.[0] : null;
    const routeDst = state.routeValid ? state.delayRoute?.path?.[state.delayRoute.path.length - 1] : null;

    for (const sw of state.switches) {
      const p = state.positions[sw];
      if (!p) continue;

      const classes = ["switch-node"];
      if (sw === state.controllerSwitch) classes.push("is-sc");
      if (sw === state.addLinkFirstNode) classes.push("selected");
      if (sw === routeSrc) classes.push("is-src");
      if (sw === routeDst) classes.push("is-dst");

      const g = svgEl("g", {
        class: classes.join(" "),
        "data-sw": sw,
        transform: `translate(${p.x}, ${p.y})`,
      });

      const circle = svgEl("circle", { r: 20, class: "switch-circle" });
      const label = svgEl("text", { class: "switch-label" });
      label.textContent = sw;
      g.append(circle, label);

      if (sw === state.controllerSwitch) {
        const tag = svgEl("text", { y: 31, class: "switch-tag" });
        tag.textContent = "ONOS接入";
        g.appendChild(tag);
      } else if (sw === routeSrc) {
        const tag = svgEl("text", { y: 31, class: "switch-tag", fill: "#4ade80" });
        tag.textContent = "SRC";
        g.appendChild(tag);
      } else if (sw === routeDst) {
        const tag = svgEl("text", { y: 31, class: "switch-tag", fill: "#fbbf24" });
        tag.textContent = "DST";
        g.appendChild(tag);
      }

      // 拖拽与点击逻辑
      g.addEventListener("mousedown", (ev) => {
        if (state.tool !== "select") return;
        ev.stopPropagation();
        state.draggingNode = sw;
        state.dragMoved = false;
      });

      g.addEventListener("click", (ev) => {
        ev.stopPropagation();
        if (state.dragMoved) return;

        if (state.tool === "pickSc") {
          setControllerSwitch(sw);
          setTool("select");
          return;
        }

        if (state.tool === "addLink") {
          if (!state.addLinkFirstNode) {
            state.addLinkFirstNode = sw;
            el.toolbarPrompt.textContent = `已选中起点 ${sw}，请点击第二台交换机完成连线`;
            renderSvgTopology();
          } else if (state.addLinkFirstNode === sw) {
            state.addLinkFirstNode = null;
            el.toolbarPrompt.textContent = "添加链路模式：请依次点击两台交换机以创建新链路";
            renderSvgTopology();
          } else {
            const first = state.addLinkFirstNode;
            state.addLinkFirstNode = null;
            addLinkBetween(first, sw);
            el.toolbarPrompt.textContent = "添加链路模式：请依次点击两台交换机以创建新链路";
          }
          return;
        }
      });

      el.layerNodes.appendChild(g);
    }
  }

  function renderProbeTable() {
    if (!state.probeResult || !state.probeMeasurements.length) {
      el.mTotalPkts.textContent = "—";
      el.mCtrlDelay.textContent = "—";
      el.mRank.textContent = "—";
      el.mResidual.textContent = "—";
      el.probeTableBody.innerHTML = `<tr><td colspan="4" style="color:var(--dim); text-align:center; padding:14px;">尚未执行 ProbeMeasurer 探测</td></tr>`;
      return;
    }

    const r = state.probeResult;
    el.mTotalPkts.textContent = state.probeMeasurements.length;
    el.mCtrlDelay.textContent = `${r.estimatedCtrlDelayMs} ms`;
    el.mRank.textContent = `${r.matrixRank} / ${r.numUnknowns}`;
    el.mResidual.textContent = `${r.maxResidualMs} ms`;

    const catMeta = {
      control_calibration: ["标定", "cal"],
      tree_branch: ["树边", "tree"],
      fundamental_cycle: ["环路", "cycle"],
    };

    el.probeTableBody.innerHTML = "";
    for (const m of state.probeMeasurements) {
      const [catText, catCls] = catMeta[m.category] || [m.category, "tree"];
      const tr = document.createElement("tr");
      tr.className = "clickable" + (state.activeProbePacketId === m.packetId ? " active-row" : "");
      tr.innerHTML = `
        <td>P${m.packetId}</td>
        <td><span class="tag ${catCls}">${catText}</span></td>
        <td style="font-size:11px; color:var(--muted);">${m.path.join(" → ")}</td>
        <td><b>${Number(m.rttMs).toFixed(3)}</b></td>
      `;
      tr.addEventListener("click", () => {
        state.activeProbePacketId = m.packetId;
        renderProbeTable();
        renderSvgTopology();
        animatePathPacket(m.path, { color: "#38bdf8", speedMsPerHop: 260, isProbe: true });
        showBanner(`回放探测包 Packet ${m.packetId}：RTT = ${Number(m.rttMs).toFixed(3)} ms`, "info", 3000);
      });
      el.probeTableBody.appendChild(tr);
    }
  }

  function renderLinkTable() {
    if (!state.edges.length) {
      el.linkTableBody.innerHTML = `<tr><td colspan="4" style="color:var(--dim); text-align:center; padding:14px;">暂无链路数据</td></tr>`;
      return;
    }

    el.linkTableBody.innerHTML = "";
    const estMap = state.probeValid ? state.probeResult?.estimatedLinkDelaysMs || {} : {};

    for (const [u, v] of state.edges) {
      const ek = E.edgeKey(u, v);
      const est = estMap[ek];
      const truth = state.trueLinkDelaysMs[ek];
      const err = est !== undefined && truth !== undefined ? Math.abs(est - truth) : null;

      const tr = document.createElement("tr");
      tr.className = "clickable" + (state.selectedEdgeKey === ek ? " active-row" : "");
      tr.innerHTML = `
        <td><b>${ek}</b></td>
        <td>${est !== undefined ? est.toFixed(3) : '<span style="color:var(--warn)">待探测</span>'}</td>
        <td>${truth !== undefined ? truth.toFixed(2) : "—"}</td>
        <td>${err !== null ? err.toFixed(3) : "—"}</td>
      `;
      tr.addEventListener("click", () => {
        state.selectedEdgeKey = state.selectedEdgeKey === ek ? null : ek;
        renderHeaderStats();
        renderSvgTopology();
        renderLinkTable();
      });
      el.linkTableBody.appendChild(tr);
    }
  }

  function renderRouteSummary() {
    if (!state.routeValid || !state.delayRoute) {
      el.routeSummaryBox.innerHTML = `<div style="color:var(--muted)">尚未规划最短路径。请先执行 ProbeMeasurer 探测，再点击「Dijkstra 最短路规划」。</div>`;
      return;
    }

    const d = state.delayRoute;
    const h = state.hopRoute;
    const saved = Math.max(0, Math.round((h.actualDelayMs - d.cost) * 1000) / 1000);
    const pct = h.actualDelayMs > 0 ? ((saved / h.actualDelayMs) * 100).toFixed(1) : "0.0";

    el.routeSummaryBox.innerHTML = `
      <div><b>最小时延路径 (Dijkstra 加权)</b> · ${d.hops.length} 跳 · <b style="color:#fbbf24">${d.cost} ms</b></div>
      <div class="path-str">${d.path.join(" → ")}</div>
      <div style="margin-top:6px;"><b>最少跳数对照</b> · ${h.hops.length} 跳 · ${h.actualDelayMs} ms</div>
      <div class="hop-str">${h.path.join(" → ")}</div>
      <div style="margin-top:6px; color:#4ade80;">选路收益：降低 ${saved} ms (${pct}%)</div>
    `;
  }

  function renderFlowTable(tracedHops) {
    if (!tracedHops || !tracedHops.length) {
      el.flowTableBody.innerHTML = `<tr><td colspan="4" style="color:var(--dim); text-align:center; padding:14px;">点击「沿最短路发包」后展示数据包逐跳轨迹</td></tr>`;
      return;
    }

    el.flowTableBody.innerHTML = "";
    for (const hop of tracedHops) {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>#${hop.step}</td>
        <td><b>${hop.from}</b>(p${hop.sport}) → <b>${hop.to}</b>(p${hop.dport})</td>
        <td>${hop.delayMs.toFixed(2)}</td>
        <td><b style="color:#fbbf24">${hop.cumulativeMs.toFixed(2)}</b></td>
      `;
      el.flowTableBody.appendChild(tr);
    }
  }

  function updateCliPreview() {
    const n = state.switches.length || parseInt(el.inputSwitches.value, 10) || 10;
    const sc = state.controllerSwitch || "S1";
    const rounds = parseInt(el.inputRounds.value, 10) || 5;
    const seedArg = state.seed != null ? ` --seed ${state.seed}` : "";
    const onosUrl = el.inputOnosUrl.value.trim() || "http://127.0.0.1:8181";
    const user = el.inputOnosUser.value.trim() || "onos";
    const pass = el.inputOnosPass.value || "rocks";

    const lines = [
      `# 1. 启动 ${n} 台随机交换机 Mininet 拓扑 (TCLink 真实时延)`,
      `sudo python3 project/control_plane/gateway_arp/scripts/topo_probe.py --switches ${n}${seedArg} --skip-probe --hold 120`,
      `# 2. 触发 ONOS ProbeMeasurer 主动探测 (接入点 Sc=${sc}, rounds=${rounds})`,
      `curl -s -u ${user}:${pass} -X POST "${onosUrl}/onos/gwarp/probe/run?sc=${sc}&rounds=${rounds}"`,
      `# 3. 应用平面 Dijkstra 最短路径规划与跳数/时延选路对比`,
      `python3 -m probing_sim --real-onos --onos-url ${onosUrl} --sc ${sc} --rounds ${rounds} --route-demo`,
    ];
    el.cliPreview.textContent = lines.join("\n");
  }

  // ------------------------------------------------------------------ SVG 节点拖拽
  function getSvgCoords(ev) {
    const pt = el.svg.createSVGPoint();
    pt.x = ev.clientX;
    pt.y = ev.clientY;
    const ctm = el.svg.getScreenCTM();
    if (!ctm) return { x: 480, y: 310 };
    const p = pt.matrixTransform(ctm.inverse());
    return { x: p.x, y: p.y };
  }

  el.svg.addEventListener("mousemove", (ev) => {
    if (!state.draggingNode) return;
    const p = getSvgCoords(ev);
    state.positions[state.draggingNode] = {
      x: Math.max(40, Math.min(920, p.x)),
      y: Math.max(92, Math.min(585, p.y)),
    };
    state.dragMoved = true;
    renderSvgTopology();
  });

  window.addEventListener("mouseup", () => {
    state.draggingNode = null;
  });

  el.svg.addEventListener("click", () => {
    if (state.selectedEdgeKey) {
      state.selectedEdgeKey = null;
      renderHeaderStats();
      renderSvgTopology();
      renderLinkTable();
    }
  });

  // 支持按 Delete / Backspace 删除选中链路
  window.addEventListener("keydown", (ev) => {
    if (ev.target.tagName === "INPUT" || ev.target.tagName === "SELECT") return;
    if ((ev.key === "Delete" || ev.key === "Backspace") && state.selectedEdgeKey) {
      deleteLinkByKey(state.selectedEdgeKey);
    }
  });

  // ------------------------------------------------------------------ 事件绑定
  el.btnModeSim.addEventListener("click", () => setMode("sim"));
  el.btnModeOnos.addEventListener("click", () => setMode("onos"));

  el.btnGenTopo.addEventListener("click", handleGenerateRandomTopology);
  el.btnFetchOnosTopo.addEventListener("click", fetchRealOnosTopology);

  el.selectSc.addEventListener("change", () => setControllerSwitch(el.selectSc.value));
  el.btnPickScMode.addEventListener("click", () => setTool("pickSc"));

  el.btnSidebarAddLink.addEventListener("click", () => setTool("addLink"));
  el.btnSidebarDelLink.addEventListener("click", () => setTool("delLink"));

  el.toolSelect.addEventListener("click", () => setTool("select"));
  el.toolAddLink.addEventListener("click", () => setTool("addLink"));
  el.toolDelLink.addEventListener("click", () => setTool("delLink"));
  el.toolPickSc.addEventListener("click", () => setTool("pickSc"));

  el.btnDeleteSelected.addEventListener("click", () => {
    if (state.selectedEdgeKey) deleteLinkByKey(state.selectedEdgeKey);
  });

  el.btnRelayout.addEventListener("click", () => {
    state.positions = E.computeGraphLayout(state.switches, state.edges, 960, 620);
    renderSvgTopology();
  });

  el.btnRunProbe.addEventListener("click", () => runProbeMeasurer(false));
  el.btnPlanRoute.addEventListener("click", planDijkstraRoute);
  el.btnSendPacket.addEventListener("click", sendPacketAlongShortestPath);
  el.btnReplayPacket.addEventListener("click", sendPacketAlongShortestPath);
  el.chkShowHopRoute.addEventListener("change", renderSvgTopology);

  el.inputRounds.addEventListener("change", updateCliPreview);
  el.inputOnosUrl.addEventListener("change", updateCliPreview);
  el.inputOnosUser.addEventListener("change", updateCliPreview);

  el.btnCopyCli.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(el.cliPreview.textContent);
      showBanner("已复制等效命令行到剪贴板", "ok", 2200);
    } catch {
      showBanner("复制失败，请手动选中命令复制", "warn", 2200);
    }
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  el.btnClearLogs.addEventListener("click", () => {
    el.logList.innerHTML = "";
  });

  // ------------------------------------------------------------------ 初始化
  handleGenerateRandomTopology();
})();
