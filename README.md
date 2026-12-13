# 软件定义网络（SDN）课程项目 · `SDN-new-version`

这是一个完整覆盖 **应用平面、控制平面、数据平面** 的 SDN 课程项目。

在 `SDN-new-version` 分支上，我们保留了之前已经写好、可直接复用的应用平面网络大脑（`brain/`）和控制平面 ONOS 跨网段代答插件（`labs-osgi/`），并针对下周要汇报的 **「基于控制器主动发包的随机拓扑构建与链路时延测量」** 新建了接口完全冻结的纯 Python 仿真包 `probing_sim/`。

> **核心原则**：接口一次定死，不再来回推翻文档。三位组员（**甲、乙、丙**）各自打开自己负责的文件，按函数里的 `# TODO` 注释填入实现即可并行完成开发。

---

## 一、三平面整体架构图

```mermaid
flowchart TB
    subgraph APP["应用平面 —— 网络大脑 (brain/)"]
        UI["前端拓扑可视化 (static/index.html)"]
        API["HTTP / WebSocket 服务 (main.py)"]
        TOPO["拓扑与主机表管理 (topo.py)"]
        PATH["最短路与最低时延选路 (path.py - Dijkstra)"]
        FLOW["流表下发与断链重算 (flow.py)"]
        UI --> API
        API --> TOPO
        API --> PATH
        API --> FLOW
    end

    subgraph CTRL["控制平面 —— ONOS 控制器、插件与主动探测仿真"]
        ONOS["ONOS 2.7.0 控制器核心"]
        PLUGIN["跨网段虚拟网关 ARP 代答插件 (labs-osgi/gwarp - 丙负责)"]
        SIM["主动发包测时延仿真模块 (probing_sim/ - 下周汇报重点)"]
        PLUGIN --> ONOS
        SIM -.->|"导出带时延权重的拓扑图"| PATH
    end

    subgraph DATA["数据平面 —— 交换机转发网络"]
        OVS["Mininet / Open vSwitch (OpenFlow 1.3)"]
        RAND["15 台随机连通交换机仿真 (S1 ~ S15)"]
    end

    ONOS -->|"北向 REST (8181)：上报拓扑 / 链路状态"| APP
    APP -->|"北向 REST (8181)：下发流表规则"| ONOS
    ONOS -->|"南向 OpenFlow (6653)：Packet-Out / 流表"| OVS
    OVS -->|"南向 OpenFlow (6653)：Packet-In"| ONOS
    SIM -->|"模拟 Packet-Out 与 RTT 回收"| RAND
```

---

## 二、仓库目录与代码状态总表

| 目录 / 文件 | 所属平面 | 负责人 | 当前状态 | 说明 |
| --- | --- | --- | --- | --- |
| `brain/` | 应用平面 | 全组共用（保留） | **已实现，直接保留** | 拓扑感知、Dijkstra 选路、流表下发、Web 可视化 |
| `labs-osgi/` | 控制平面 | 丙（保留） | **已实现，直接保留** | ONOS Java 插件 `com.synx.gwarp`，负责跨网段虚拟网关 ARP 代答 |
| `labs/` | 实验资料 | 全组共用 | **已保留** | 10 份课程实验指导书（`.docx`） |
| `probing_sim/models.py` | 控制平面仿真 | 全组冻结契约 | **已实现，禁止修改** | 统一数据结构与键归一化规则（真值隔离） |
| `probing_sim/topology.py` | 控制平面仿真 | **甲** | **TODO（3 个函数）** | 15 节点随机连通图、RTT 模拟、向 `brain` 导出带权图 |
| `probing_sim/planner.py` | 控制平面仿真 | **乙** | **TODO（3 个函数）** | BFS 生成树、树路径回溯、`M+1` 满秩发包规划 |
| `probing_sim/solver.py` | 控制平面仿真 | **乙** | **TODO（3 个函数）** | 组装线性方程组、高斯消元最小二乘解算时延 |
| `probing_sim/output.py` | 控制平面仿真 | **丙** | **TODO（2 个函数）** | 答辩三段式输出报告、跳数 vs 时延选路对比 |
| `probing_sim/cli.py` | 控制平面仿真 | **丙** | **TODO（2 个函数）** | 命令行参数解析与四步全流程串联 |
| `probing_sim/tests/test_contracts.py` | 契约与验收测试 | 全组共用 | **已实现，可直接跑** | 当前验证接口签名；TODO 写完后自动跑端到端精度验收 |

---

## 三、文档导航（全组只需要看这 3 份）

我们删除了之前容易让人看晕的 10 份旧文档，只保留 3 份职责清晰、语言直白的新文档：

1. [01_架构设计与协作接口契约.md](file:///d:/Software-Defined-Networking/docs/01_架构设计与协作接口契约.md)
   - 看完就能直接开工：项目整体怎么分工、为什么还要保留丙的插件、每个冻结数据结构是什么、**甲乙丙每个人要填哪些 `TODO` 函数**、怎么测试。
2. [02_项目底层原理与答辩追问细节手册.md](file:///d:/Software-Defined-Networking/docs/02_项目底层原理与答辩追问细节手册.md)
   - 答辩前防追问必读：把**跨网段插件原理、OVS 流表与 Packet-In、单点接入 RTT 物理模型、为什么满秩才能解算、下三角方程组与路径差值法的关系**全部拆开讲透，并按甲、乙、丙分别列出高频追问和标准答案。
3. [03_下周链路时延答辩大纲与思维链.md](file:///d:/Software-Defined-Networking/docs/03_下周链路时延答辩大纲与思维链.md)
   - 上台汇报直接照着讲：包含完整因果思维链、11 页 PPT 逐页大纲（每页明确写清主讲人、核心逻辑、图表建议、过渡串词和老师可能打断的点）。

---

## 四、常用命令

### 1. 检查冻结接口契约（现在就能跑）

```bash
python3 -m unittest probing_sim/tests/test_contracts.py -v
```

- 在大家还没填完 `TODO` 时：`TestFrozenModelsAndSignatures` 会全部 **PASS**，`TestEndToEndWhenImplemented` 会安全 **SKIP**；
- 大家把 `TODO` 全部填完后：同一条命令会自动验证 15 节点连通性、每次运行随机性、矩阵满秩性和零噪声解算误差 `< 1e-6 ms`。

### 2. 运行下周答辩演示（TODO 完成后使用）

```bash
# 每次运行都会生成全新的 15 交换机随机拓扑与随机 ONOS 接入点
python3 -m probing_sim

# 校验模式：在输出里并列显示底层真实时延与解算绝对误差
python3 -m probing_sim --verify

# 闭环模式：额外演示把解算出的链路时延喂给 brain/path.py 后的选路变化
python3 -m probing_sim --verify --route-demo

# 抖动模式：模拟网络存在 0.05 ms 随机抖动时的解算表现
python3 -m probing_sim --seed 42 --jitter 0.05 --verify
```

### 3. 运行原有应用平面 `brain/`

原有应用平面的启动与自检脚本保持不变，位于 `brain/run.sh`（需要真实 ONOS + Mininet 环境）。
