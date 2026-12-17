/**
 * SDN 核心算法引擎（与 project/data_plane、project/control_plane/gateway_arp、
 * project/application_plane/path.py 保持 1:1 逻辑对齐，零外部依赖）。
 */

const CONTROL_NODE = "ONOS";

/** 自然排序键：S1, S2, ..., S10, S15 */
function switchSortKey(name) {
  const m = /^([A-Za-z_]+)(\d+)$/.exec(String(name));
  if (m) return [m[1], parseInt(m[2], 10), name];
  return [String(name), 0, String(name)];
}

function compareSwitches(a, b) {
  const ka = switchSortKey(a);
  const kb = switchSortKey(b);
  if (ka[0] !== kb[0]) return ka[0] < kb[0] ? -1 : 1;
  if (ka[1] !== kb[1]) return ka[1] - kb[1];
  return ka[2] < kb[2] ? -1 : ka[2] > kb[2] ? 1 : 0;
}

function normalizeEdge(u, v) {
  if (u === v) throw new Error(`Self-loop is not allowed: ${u}`);
  return compareSwitches(u, v) <= 0 ? [u, v] : [v, u];
}

function edgeKey(u, v) {
  const [a, b] = normalizeEdge(u, v);
  return `${a}-${b}`;
}

function parseEdgeKey(key) {
  const idx = key.indexOf("-");
  return [key.slice(0, idx), key.slice(idx + 1)];
}

/** Mulberry32 可复现伪随机数生成器 */
function createRng(seed) {
  let state = (seed == null ? Math.floor(Math.random() * 0xffffffff) : (seed >>> 0)) || 1;
  return {
    next() {
      state = (state + 0x6d2b79f5) >>> 0;
      let t = Math.imul(state ^ (state >>> 15), 1 | state);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    },
    randInt(min, maxInclusive) {
      return min + Math.floor(this.next() * (maxInclusive - min + 1));
    },
    uniform(lo, hi) {
      return lo + this.next() * (hi - lo);
    },
    choice(arr) {
      return arr[Math.floor(this.next() * arr.length)];
    },
    shuffle(arr) {
      const a = arr.slice();
      for (let i = a.length - 1; i > 0; i--) {
        const j = Math.floor(this.next() * (i + 1));
        [a[i], a[j]] = [a[j], a[i]];
      }
      return a;
    },
    gauss(mean = 0, std = 1) {
      if (std <= 0) return mean;
      let u1 = 0;
      let u2 = 0;
      while (u1 === 0) u1 = this.next();
      while (u2 === 0) u2 = this.next();
      const z = Math.sqrt(-2.0 * Math.log(u1)) * Math.cos(2.0 * Math.PI * u2);
      return mean + z * std;
    },
  };
}

/**
 * 步骤 1：随机生成 N 台交换机的连通带环拓扑与 TCLink 真实时延
 * 与 topo_probe.py / topology_generator.py 保持一致。
 */
function generateRandomTopology({
  numSwitches = 10,
  extraEdgeProb = 0.18,
  delayMin = 2.0,
  delayMax = 20.0,
  ctrlDelayMin = 0.8,
  ctrlDelayMax = 2.5,
  seed = null,
} = {}) {
  const n = Math.max(3, Math.min(30, parseInt(numSwitches, 10) || 10));
  const prob = Math.max(0, Math.min(1, Number(extraEdgeProb)));
  const usedSeed = seed === "" || seed === null || seed === undefined ? Math.floor(Math.random() * 100000) : parseInt(seed, 10);
  const rng = createRng(usedSeed);

  const switches = [];
  for (let i = 1; i <= n; i++) switches.push(`S${i}`);
  switches.sort(compareSwitches);

  // 1) 随机生成树保连通
  const shuffled = rng.shuffle(switches);
  const edgeSet = new Set();
  for (let i = 1; i < n; i++) {
    const parent = shuffled[Math.floor(rng.next() * i)];
    edgeSet.add(edgeKey(parent, shuffled[i]));
  }

  // 2) 随机补边造环
  const candidates = [];
  for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++) {
      const k = edgeKey(switches[i], switches[j]);
      if (!edgeSet.has(k)) candidates.push(k);
    }
  }

  const extra = [];
  const rem = [];
  for (const k of candidates) {
    if (rng.next() < prob) extra.push(k);
    else rem.push(k);
  }
  if (n >= 4 && extra.length < 2 && rem.length > 0) {
    const need = Math.min(2 - extra.length, rem.length);
    const shuffledRem = rng.shuffle(rem);
    for (let i = 0; i < need; i++) extra.push(shuffledRem[i]);
  }
  for (const k of extra) edgeSet.add(k);

  const edges = Array.from(edgeSet)
    .map(parseEdgeKey)
    .sort((a, b) => compareSwitches(a[0], b[0]) || compareSwitches(a[1], b[1]));

  const trueLinkDelaysMs = {};
  for (const [u, v] of edges) {
    trueLinkDelaysMs[edgeKey(u, v)] = Math.round(rng.uniform(delayMin, delayMax) * 100) / 100;
  }
  const trueCtrlDelayMs = Math.round(rng.uniform(ctrlDelayMin, ctrlDelayMax) * 100) / 100;
  const controllerSwitch = rng.choice(switches);

  return {
    switches,
    edges,
    adjacency: buildAdjacency(switches, edges),
    controllerSwitch,
    trueLinkDelaysMs,
    trueCtrlDelayMs,
    seed: usedSeed,
  };
}

function buildAdjacency(switches, edges) {
  const adj = {};
  for (const s of switches) adj[s] = [];
  for (const [u, v] of edges) {
    if (adj[u] && !adj[u].includes(v)) adj[u].push(v);
    if (adj[v] && !adj[v].includes(u)) adj[v].push(u);
  }
  for (const s of switches) adj[s].sort(compareSwitches);
  return adj;
}

/** 连通性检测：返回 { connected, visitedCount, unreachable } */
function checkConnectivity(switches, adjacency, root) {
  if (!switches.length) return { connected: false, visitedCount: 0, unreachable: [] };
  const start = root && adjacency[root] ? root : switches[0];
  const visited = new Set([start]);
  const queue = [start];
  while (queue.length) {
    const cur = queue.shift();
    for (const nxt of adjacency[cur] || []) {
      if (!visited.has(nxt)) {
        visited.add(nxt);
        queue.push(nxt);
      }
    }
  }
  const unreachable = switches.filter((s) => !visited.has(s));
  return {
    connected: unreachable.length === 0,
    visitedCount: visited.size,
    unreachable,
  };
}

/**
 * 步骤 2：ProbeMeasurer BFS 生成树与 M + 1 满秩探测路径规划
 * 与 ProbePlannerSolver.java / planner.py 完全一致。
 */
function planProbingPaths(switches, edges, adjacency, controllerSwitch) {
  if (!switches.includes(controllerSwitch)) {
    throw new Error(`ONOS 接入交换机 ${controllerSwitch} 不在当前拓扑中`);
  }

  const parentMap = { [controllerSwitch]: null };
  const bfsOrder = [controllerSwitch];
  const treeEdges = [];
  const treeEdgeSet = new Set();
  const queue = [controllerSwitch];

  while (queue.length) {
    const cur = queue.shift();
    for (const nxt of adjacency[cur] || []) {
      if (!(nxt in parentMap)) {
        parentMap[nxt] = cur;
        bfsOrder.push(nxt);
        const ek = edgeKey(cur, nxt);
        treeEdges.push(normalizeEdge(cur, nxt));
        treeEdgeSet.add(ek);
        queue.push(nxt);
      }
    }
  }

  if (bfsOrder.length !== switches.length) {
    const isolated = switches.filter((s) => !(s in parentMap));
    throw new Error(`拓扑不连通（不可达节点: ${isolated.join(", ")}），无法进行全网探测`);
  }

  const chordEdges = edges.filter(([u, v]) => !treeEdgeSet.has(edgeKey(u, v)));

  function traceTreePath(target) {
    const path = [];
    let cur = target;
    const seen = new Set();
    while (cur !== null && cur !== undefined) {
      if (seen.has(cur)) throw new Error("Spanning tree cycle detected");
      seen.add(cur);
      path.push(cur);
      if (cur === controllerSwitch) break;
      cur = parentMap[cur];
    }
    path.reverse();
    return path;
  }

  const packets = [];
  let nextId = 1;

  // Packet 1: 控制信道标定包 ONOS -> Sc -> ONOS
  packets.push({
    packetId: nextId++,
    category: "control_calibration",
    targetEdge: null,
    path: [CONTROL_NODE, controllerSwitch, CONTROL_NODE],
  });

  // Packet 2..N: BFS 树边往返包
  for (let i = 1; i < bfsOrder.length; i++) {
    const u = bfsOrder[i];
    const tp = traceTreePath(u);
    const fullPath = [CONTROL_NODE, ...tp, ...tp.slice(0, -1).reverse(), CONTROL_NODE];
    packets.push({
      packetId: nextId++,
      category: "tree_branch",
      targetEdge: edgeKey(parentMap[u], u),
      path: fullPath,
    });
  }

  // Packet N+1..M+1: 非树边基本环路包
  for (const [u, v] of chordEdges) {
    const pu = traceTreePath(u);
    const pv = traceTreePath(v);
    const fullPath = [CONTROL_NODE, ...pu, ...pv.slice().reverse(), CONTROL_NODE];
    packets.push({
      packetId: nextId++,
      category: "fundamental_cycle",
      targetEdge: edgeKey(u, v),
      path: fullPath,
    });
  }

  return {
    controllerSwitch,
    totalPackets: packets.length,
    packets,
    parentMap,
    treeEdges,
    chordEdges,
  };
}

/** 模拟多轮中位数 RTT 采样（与真机 rounds 取中位数一致） */
function simulateProbeRtts(plan, trueLinkDelaysMs, trueCtrlDelayMs, { jitterStdMs = 0.08, rounds = 5 } = {}) {
  const rng = createRng(null);
  const r = Math.max(1, parseInt(rounds, 10) || 5);
  const jitter = Math.max(0, Number(jitterStdMs) || 0);

  return plan.packets.map((pkt) => {
    let baseRtt = 2.0 * trueCtrlDelayMs;
    for (let i = 1; i <= pkt.path.length - 3; i++) {
      const ek = edgeKey(pkt.path[i], pkt.path[i + 1]);
      const d = trueLinkDelaysMs[ek];
      if (d === undefined) throw new Error(`Missing true delay for edge ${ek}`);
      baseRtt += d;
    }

    const samples = [];
    for (let k = 0; k < r; k++) {
      const val = jitter > 0 ? Math.max(0.05, baseRtt + rng.gauss(0, jitter)) : baseRtt;
      samples.push(val);
    }
    samples.sort((a, b) => a - b);
    const median = samples[Math.floor(samples.length / 2)];
    return {
      packetId: pkt.packetId,
      category: pkt.category,
      targetEdge: pkt.targetEdge,
      path: pkt.path,
      rttMs: Math.round(median * 1000) / 1000,
    };
  });
}

/**
 * 步骤 3：法方程 (A^T A) x = A^T r + 部分主元高斯消元求解单跳链路时延
 * 与 solver.py / ProbePlannerSolver.java 完全一致。
 */
function solveLinkDelays(edges, plan, measurements) {
  const orderedKeys = edges.map(([u, v]) => edgeKey(u, v));
  const edgeToCol = {};
  orderedKeys.forEach((k, idx) => {
    edgeToCol[k] = idx + 1;
  });

  const numCols = orderedKeys.length + 1;
  const measById = {};
  for (const m of measurements) measById[m.packetId] = m;

  const A = [];
  const r = [];
  for (const pkt of plan.packets) {
    const row = new Array(numCols).fill(0);
    row[0] = 2.0;
    for (let i = 1; i <= pkt.path.length - 3; i++) {
      const ek = edgeKey(pkt.path[i], pkt.path[i + 1]);
      const col = edgeToCol[ek];
      if (col === undefined) throw new Error(`Unknown edge ${ek} in probe path`);
      row[col] += 1.0;
    }
    A.push(row);
    r.push(measById[pkt.packetId].rttMs);
  }

  // 构造法方程 G = A^T A, b = A^T r
  const G = Array.from({ length: numCols }, () => new Array(numCols).fill(0));
  const b = new Array(numCols).fill(0);
  for (let row = 0; row < A.length; row++) {
    const ar = A[row];
    const rv = r[row];
    for (let i = 0; i < numCols; i++) {
      if (ar[i] === 0) continue;
      b[i] += ar[i] * rv;
      for (let j = 0; j < numCols; j++) {
        if (ar[j] === 0) continue;
        G[i][j] += ar[i] * ar[j];
      }
    }
  }

  // 增广矩阵部分主元高斯消元
  const aug = G.map((row, idx) => [...row, b[idx]]);
  const tol = 1e-9;
  let rank = 0;

  for (let col = 0; col < numCols; col++) {
    let pivotRow = col;
    let maxAbs = Math.abs(aug[col][col]);
    for (let row = col + 1; row < numCols; row++) {
      const val = Math.abs(aug[row][col]);
      if (val > maxAbs) {
        maxAbs = val;
        pivotRow = row;
      }
    }
    if (maxAbs <= tol) continue;
    rank++;
    if (pivotRow !== col) {
      [aug[col], aug[pivotRow]] = [aug[pivotRow], aug[col]];
    }
    const pivot = aug[col][col];
    for (let row = col + 1; row < numCols; row++) {
      const factor = aug[row][col] / pivot;
      if (Math.abs(factor) <= 1e-15) continue;
      for (let j = col; j <= numCols; j++) {
        aug[row][j] -= factor * aug[col][j];
      }
    }
  }

  if (rank < numCols) {
    throw new Error(`探测系数矩阵不满秩 (rank=${rank} < ${numCols})，无法唯一解算`);
  }

  const x = new Array(numCols).fill(0);
  for (let i = numCols - 1; i >= 0; i--) {
    let sum = aug[i][numCols];
    for (let j = i + 1; j < numCols; j++) {
      sum -= aug[i][j] * x[j];
    }
    x[i] = sum / aug[i][i];
  }

  let maxResidualMs = 0;
  for (let row = 0; row < A.length; row++) {
    let pred = 0;
    for (let j = 0; j < numCols; j++) pred += A[row][j] * x[j];
    maxResidualMs = Math.max(maxResidualMs, Math.abs(pred - r[row]));
  }

  const estimatedLinkDelaysMs = {};
  orderedKeys.forEach((k, idx) => {
    estimatedLinkDelaysMs[k] = Math.max(0.01, Math.round(x[idx + 1] * 1000) / 1000);
  });

  return {
    estimatedCtrlDelayMs: Math.max(0.01, Math.round(x[0] * 1000) / 1000),
    estimatedLinkDelaysMs,
    matrixRank: rank,
    numUnknowns: numCols,
    maxResidualMs: Math.round(maxResidualMs * 10000) / 10000,
  };
}

/** 构造与 application_plane/path.py 一致的有向邻接图（含端口号与权重） */
function buildBrainGraph(switches, adjacency, linkDelaysMs = null) {
  const portMap = {};
  for (const u of switches) {
    const nbrs = adjacency[u] || [];
    nbrs.forEach((v, idx) => {
      portMap[`${u}->${v}`] = idx + 1;
    });
  }

  const graph = {};
  for (const u of switches) {
    graph[u] = {};
    for (const v of adjacency[u] || []) {
      const ek = edgeKey(u, v);
      const weight = linkDelaysMs ? Math.max(0.01, Number(linkDelaysMs[ek] ?? 1.0)) : 1.0;
      graph[u][v] = {
        sport: portMap[`${u}->${v}`],
        dport: portMap[`${v}->${u}`],
        weight,
      };
    }
  }
  return graph;
}

/**
 * 步骤 4：应用平面加权 Dijkstra 最短路径算法（与 project/application_plane/path.py 一致）
 */
function dijkstra(graph, src, dst) {
  if (src === dst) return { path: [src], cost: 0, outPorts: [], hops: [] };
  if (!graph[src] || !graph[dst]) return null;

  const dist = { [src]: 0 };
  const parent = {};
  const visited = new Set();
  const nodes = Object.keys(graph);

  while (true) {
    let cur = null;
    let best = Infinity;
    for (const node of nodes) {
      if (!visited.has(node) && (dist[node] ?? Infinity) < best) {
        best = dist[node];
        cur = node;
      }
    }
    if (cur === null || cur === dst) break;
    visited.add(cur);

    for (const [nbr, edge] of Object.entries(graph[cur] || {})) {
      const w = Number(edge.weight ?? 1);
      if (w < 0) throw new Error("Dijkstra requires non-negative edge weights");
      const cand = best + w;
      if (cand < (dist[nbr] ?? Infinity)) {
        dist[nbr] = cand;
        parent[nbr] = cur;
      }
    }
  }

  if (!(dst in dist)) return null;

  const path = [dst];
  while (path[path.length - 1] !== src) {
    path.push(parent[path[path.length - 1]]);
  }
  path.reverse();

  const outPorts = [];
  const hops = [];
  let cumulative = 0;
  for (let i = 0; i < path.length - 1; i++) {
    const u = path[i];
    const v = path[i + 1];
    const edge = graph[u][v];
    outPorts.push(edge.sport);
    cumulative += edge.weight;
    hops.push({
      step: i + 1,
      from: u,
      to: v,
      sport: edge.sport,
      dport: edge.dport,
      delayMs: Math.round(edge.weight * 1000) / 1000,
      cumulativeMs: Math.round(cumulative * 1000) / 1000,
    });
  }

  return {
    path,
    cost: Math.round(dist[dst] * 1000) / 1000,
    outPorts,
    hops,
  };
}

/** 力导向 + 环形初值布局：自动把交换机均匀排布在画布内，避免遮挡 */
function computeGraphLayout(switches, edges, width = 960, height = 620) {
  const n = switches.length;
  const cx = width * 0.5;
  const cy = height * 0.54;
  const rx = Math.min(width * 0.36, 260 + n * 5);
  const ry = Math.min(height * 0.35, 190 + n * 4);

  const pos = {};
  switches.forEach((s, i) => {
    const angle = (2 * Math.PI * i) / n - Math.PI / 2;
    pos[s] = {
      x: cx + rx * Math.cos(angle),
      y: cy + ry * Math.sin(angle),
    };
  });

  // 轻量 Fruchterman-Reingold 迭代微调，减少边交叉
  const area = (width - 180) * (height - 180);
  const k = Math.sqrt(area / Math.max(n, 1)) * 0.85;
  const iterations = 110;

  for (let iter = 0; iter < iterations; iter++) {
    const disp = {};
    for (const s of switches) disp[s] = { x: 0, y: 0 };

    // 排斥力
    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        const u = switches[i];
        const v = switches[j];
        const dx = pos[u].x - pos[v].x;
        const dy = pos[u].y - pos[v].y;
        const dist = Math.hypot(dx, dy) || 0.01;
        const force = (k * k) / dist;
        const fx = (dx / dist) * force;
        const fy = (dy / dist) * force;
        disp[u].x += fx;
        disp[u].y += fy;
        disp[v].x -= fx;
        disp[v].y -= fy;
      }
    }

    // 吸引力
    for (const [u, v] of edges) {
      const dx = pos[u].x - pos[v].x;
      const dy = pos[u].y - pos[v].y;
      const dist = Math.hypot(dx, dy) || 0.01;
      const force = (dist * dist) / k;
      const fx = (dx / dist) * force * 0.65;
      const fy = (dy / dist) * force * 0.65;
      disp[u].x -= fx;
      disp[u].y -= fy;
      disp[v].x += fx;
      disp[v].y += fy;
    }

    // 温和向心力
    for (const s of switches) {
      disp[s].x += (cx - pos[s].x) * 0.04;
      disp[s].y += (cy - pos[s].y) * 0.04;
    }

    const temp = 28 * (1 - iter / iterations) + 1.5;
    for (const s of switches) {
      const d = Math.hypot(disp[s].x, disp[s].y) || 0.01;
      pos[s].x += (disp[s].x / d) * Math.min(d, temp);
      pos[s].y += (disp[s].y / d) * Math.min(d, temp);
      pos[s].x = Math.max(76, Math.min(width - 76, pos[s].x));
      pos[s].y = Math.max(115, Math.min(height - 56, pos[s].y));
    }
  }

  return pos;
}

window.SDNEngine = {
  CONTROL_NODE,
  compareSwitches,
  normalizeEdge,
  edgeKey,
  parseEdgeKey,
  generateRandomTopology,
  buildAdjacency,
  checkConnectivity,
  planProbingPaths,
  simulateProbeRtts,
  solveLinkDelays,
  buildBrainGraph,
  dijkstra,
  computeGraphLayout,
};
