# 软件定义网络（SDN）课程项目 · `SDN-new-version`

这是一个完整覆盖 **应用平面、控制平面、数据平面** 的 SDN 课程项目，当前已切换为 **Mininet + ONOS 2.7.0 真实环境（加分档完整闭环）**。

在 `SDN-new-version` 分支上，我们保留了之前已实现的应用平面网络大脑（`brain/`）和跨网段网关代答插件（`labs-osgi/gwarp/`），并围绕「基于控制器主动发包的 15 交换机随机拓扑构建与链路时延测量」冻结了两套 **1:1 镜像对应** 的 `TODO` 接口骨架：
- **控制平面 Java 插件**：`labs-osgi/delay/`（`com.synx.delay`）—— 真实 `Packet-Out / Packet-In` 周期性探测、解算、持久化与北向 REST 上报；
- **Mininet 启动与展示工具**：`probing_sim/` —— 随机拉起 15 台 OVS 交换机（`TCLink` 真实内核时延）、拉取 ONOS 插件北向报告、按老师要求三段式打印，并支持无环境离线算法自测。

> **核心原则**：接口一次冻结，不再反复推翻。三位组员（**甲、乙、丙**）各自打开自己负责的文件，按 `# TODO` / `// TODO` 注释填入实现即可并行开发。

---

## 一、三平面整体架构图（Mininet + ONOS 真实环境）

```mermaid
flowchart TB
    subgraph APP["应用平面 —— 网络大脑 (brain/ + probing_sim/cli.py)"]
        CLI["答辩展示 CLI (probing_sim/cli.py & output.py)"]
        UI["前端拓扑可视化 (brain/static/index.html)"]
        API["HTTP / WebSocket 服务 (brain/main.py)"]
        TOPO["拓扑与时延权重 (brain/topo.py & delay.py)"]
        PATH["加权 Dijkstra 最小时延选路 (brain/path.py)"]
        FLOW["流表下发与断链重算 (brain/flow.py)"]
        UI --> API
        API --> TOPO
        API --> PATH
        API --> FLOW
    end

    subgraph CTRL["控制平面 —— ONOS 2.7.0 控制器与双 OSGi 插件"]
        ONOS["ONOS 2.7.0 核心服务 (Device / Link / FlowRule / Packet)"]
        DELAY_APP["主动探测测时延插件 (labs-osgi/delay · com.synx.delay)"]
        GWARP_APP["跨网段网关 ARP 代答插件 (labs-osgi/gwarp · com.synx.gwarp)"]
        DELAY_APP --> ONOS
        GWARP_APP --> ONOS
    end

    subgraph DATA["数据平面 —— 真实 Mininet + Open vSwitch"]
        MN["15 台 OVS 交换机随机拓扑 (s1~s15, OpenFlow 1.3, TCLink 真实时延)"]
    end

    DELAY_APP -->|"北向 REST (:8181): /onos/delay/report & /links"| APP
    APP -->|"北向 REST (:8181): 触发探测 / POST 流表"| ONOS
    ONOS -->|"南向 OpenFlow (:6653): Packet-Out (0x88b5) & FLOW_MOD"| MN
    MN -->|"南向 OpenFlow (:6653): Packet-In (0x88b5 / 0x0806)"| ONOS
```

---

## 二、仓库目录与代码状态总表

| 目录 / 文件 | 所属平面 | 负责人 | 当前状态 | 说明 |
| --- | --- | --- | --- | --- |
| `brain/` | 应用平面 | 全组共用（保留） | **已实现，直接保留** | 拓扑感知、加权 Dijkstra、流表下发、Web 可视化 |
| `brain/onos_async.py` | 应用平面 | **甲** | **新增 1 个 TODO** | 仅追加 `fetch_plugin_link_delays()` 拉取 `/onos/delay/links` |
| `labs-osgi/gwarp/` | 控制平面 | **丙**（保留） | **已实现，直接保留** | ONOS 插件 `com.synx.gwarp`，跨网段虚拟网关 ARP 代答 |
| `labs-osgi/delay/DelayModels.java` | 控制平面 | 全组冻结契约 | **已实现，禁止修改** | Java 版冻结数据模型、自然排序与 DPID 互转 |
| `labs-osgi/delay/DelayProbeService.java` | 控制平面 | 全组冻结契约 | **已实现，禁止修改** | OSGi 对外服务接口 |
| `labs-osgi/delay/DelayWebApplication.java` | 控制平面 | 全组冻结契约 | **已实现，禁止修改** | JAX-RS REST 注册入口 |
| `labs-osgi/delay/ProbePlanner.java` | 控制平面 | **乙** | **TODO（3 个方法）** | 纯 JDK：BFS 生成树与 `M+1` 满秩发包规划 |
| `labs-osgi/delay/DelaySolver.java` | 控制平面 | **乙** | **TODO（3 个方法）** | 纯 JDK：线性方程组建模与最小二乘求解 |
| `labs-osgi/delay/ProbePdu.java` | 控制平面 | **丙** | **TODO（2 个方法）** | 自定义 20B 探测帧序列化与反序列化（`BasePacket`） |
| `labs-osgi/delay/DelayProbeComponent.java` | 控制平面 | **丙** | **TODO（核心组件）** | 周期发包、导向流表（`PortNumber.IN_PORT`）、收包测 RTT、平滑持久化 |
| `labs-osgi/delay/DelayWebResource.java` | 控制平面 | **丙** | **TODO（3 个接口）** | 北向 REST：`GET /report`、`GET /links`、`POST /probe` |
| `probing_sim/models.py` | Python 工具层 | 全组冻结契约 | **已实现，禁止修改** | 与 Java `DelayModels` 1:1 对应的冻结数据结构 |
| `probing_sim/topology.py` | Python 工具层 | **甲** | **TODO（5 个函数）** | 随机拓扑生成、**Mininet TCLink 拉起**、**ONOS 北向报告拉取**、导出 `brain` 图、离线 RTT 模拟 |
| `probing_sim/planner.py` | Python 工具层 | **乙** | **TODO（3 个函数）** | `ProbePlanner.java` 的离线验证镜像 |
| `probing_sim/solver.py` | Python 工具层 | **乙** | **TODO（3 个函数）** | `DelaySolver.java` 的离线验证镜像 |
| `probing_sim/output.py` | Python 工具层 | **丙** | **TODO（2 个函数）** | 答辩三段式输出报告、跳数 vs 时延选路对比 |
| `probing_sim/cli.py` | Python 工具层 | **丙** | **TODO（2 个函数）** | 统一命令行入口（拉起 Mininet / 拉取 ONOS / 离线自测） |
| `probing_sim/tests/test_contracts.py` | 契约测试 | 全组共用 | **已实现，可直接跑** | 验证模型、DPID 转换与全部 15 个 Python 冻结签名 |

---

## 三、文档导航（全组只需要看这 3 份）

1. [01_架构设计与协作接口契约.md](file:///d:/Software-Defined-Networking/docs/01_架构设计与协作接口契约.md)
   - 看完直接开工：Python 与 Java 插件双侧 1:1 契约、甲乙丙各自 `TODO` 清单、以及 4 终端联调步骤。
2. [02_项目底层原理与答辩追问细节手册.md](file:///d:/Software-Defined-Networking/docs/02_项目底层原理与答辩追问细节手册.md)
   - 答辩防追问必读：讲透 `TCLink`、DPID/端口对齐、满秩下三角方程组、`VLAN_VID + IN_PORT` 无冲突流表、`PortNumber.IN_PORT` 原路折返、`ProbePdu` 序列化以及与 `gwarp` 插件正交共存原理。
3. [03_下周链路时延答辩大纲与思维链.md](file:///d:/Software-Defined-Networking/docs/03_下周链路时延答辩大纲与思维链.md)
   - 上台汇报直接照着讲：真实 Mininet + ONOS 加分档的完整因果思维链与 11 页 PPT 分工大纲（甲 1–4 页、乙 5–8 页、丙 9–11 页）。

---

## 四、常用命令速查

### 1. 接口契约自检（无需启动 Mininet/ONOS）

```bash
python3 -m unittest probing_sim/tests/test_contracts.py -v
```

### 2. 编译并部署 ONOS 测时延插件（`labs-osgi/delay`）

```bash
cd labs-osgi/delay && mvn -q -B clean install -Dmaven.test.skip=true
# 通过 REST 热部署并激活（示例）：
curl -u karaf:karaf -X POST -H 'Content-Type: application/octet-stream' \
     --data-binary @target/delay-1.0.oar \
     "http://127.0.0.1:8181/onos/v1/applications?activate=true"
```

### 3. 启动真实 15 交换机随机拓扑并输出答辩报告（TODO 完成后）

```bash
# 终端 A：拉起随机 15 台 OVS 交换机并注入真实 TCLink 时延
sudo python3 -m probing_sim --start-mininet --verify-file /tmp/mn_truth.json

# 终端 B：触发插件真实发包探测，拉取北向报告并打印三段式答辩输出 + 误差校验 + 选路对比
python3 -m probing_sim --onos-url http://127.0.0.1:8181 --trigger --verify-file /tmp/mn_truth.json --route-demo

# 离线自测（无 Mininet/ONOS 环境时快速验证乙的算法）
python3 -m probing_sim --offline-sim --verify --route-demo
```
