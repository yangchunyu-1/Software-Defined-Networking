# 软件定义网络（SDN）课程项目

这是一个严格按 **SDN 三平面解耦** 组织的 **Mininet + ONOS 2.7.0 真实环境** 课程项目。根目录只保留 **`project/`**（全部项目代码）和 **`docs/`**（全部文档、实验指导书与汇报材料）两个文件夹。

---

## 一、目录结构（彻底解耦）

```text
Software-Defined-Networking/
├── README.md                              # 项目总入口
├── project/                               # 【全部代码】严格按 SDN 三平面拆分
│   ├── data_plane/                        # 1. 数据平面（Python · 甲负责）
│   │   ├── topology_spec.py               #    冻结数据结构与 DPID 互转工具（已实现）
│   │   ├── topology_generator.py          #    15 交换机随机连通环图生成与基线导出（TODO · 甲）
│   │   ├── mininet_runner.py              #    Mininet + OVS OpenFlow13 + TCLink 启动器（TODO · 甲）
│   │   └── tests/test_contracts.py        #    数据平面契约测试
│   ├── control_plane/                     # 2. 控制平面（ONOS 2.7.0 Java 插件 · 乙/丙负责）
│   │   ├── delay_probing/                 #    主动发包测时延插件 com.synx.delay (0x88b5)
│   │   │   └── src/main/java/com/synx/delay/
│   │   │       ├── DelayModels.java       #      冻结数据模型（已实现）
│   │   │       ├── DelayProbeService.java #      OSGi 对外服务接口（已实现）
│   │   │       ├── ProbePlanner.java      #      BFS 生成树与 M+1 满秩探测规划（TODO · 乙）
│   │   │       ├── DelaySolver.java       #      线性方程组与最小二乘解算（TODO · 乙）
│   │   │       ├── ProbePdu.java          #      自定义 20B 探测帧（TODO · 丙）
│   │   │       ├── DelayProbeComponent.java #    周期发包、导向流表、RTT 采集（TODO · 丙）
│   │   │       ├── DelayWebApplication.java #    JAX-RS 注册（已实现）
│   │   │       └── DelayWebResource.java  #      北向 REST /report /links /probe（TODO · 丙）
│   │   └── gateway_arp/                   #    跨网段虚拟网关 ARP 代答插件 com.synx.gwarp (0x0806，已保留)
│   └── application_plane/                 # 3. 应用平面（Python · 网络大脑，原 brain/）
│       ├── config.py                      #    统一环境与插件 REST 配置
│       ├── onos_async.py                  #    北向 aiohttp 客户端（新增 2 个 TODO · 甲）
│       ├── topo.py                        #    拓扑建模与 diff（新增 apply_link_delays TODO · 甲）
│       ├── path.py                        #    加权 Dijkstra 最短路（已实现 · 乙）
│       ├── flow.py                        #    流表下发与断链重算（已实现 · 乙）
│       ├── delay_cli.py                   #    答辩三段式输出与跳数/时延选路对比 CLI（TODO · 丙）
│       ├── main.py                        #    Sanic 服务与 WebSocket（已实现 · 丙）
│       ├── static/index.html              #    前端拓扑可视化（已实现 · 丙）
│       └── tests/                         #    单元与契约测试
└── docs/                                  # 【全部文档与资料】与代码彻底分离
    ├── 01_架构设计与协作接口契约.md         # 唯一协作契约 + 三人 TODO 清单
    ├── 02_项目底层原理与答辩追问细节手册.md # 原理深挖与答辩追问标准答案
    ├── 03_下周链路时延答辩大纲与思维链.md   # 11 页 PPT 大纲与真机演示流程
    └── labs/                              # 10 份课程实验指导书（.docx）
```

> **三平面解耦铁律**：`data_plane/`、`control_plane/`、`application_plane/` 三者**互不直接 `import` 对方代码**，只通过 **OpenFlow 1.3 (`:6653`)** 和 **北向 HTTP REST (`:8181`)** 交互。

---

## 二、三平面通信架构图

```mermaid
flowchart TB
    subgraph APP["应用平面 project/application_plane/"]
        CLI["delay_cli.py · 三段式输出与选路对比"]
        MAIN["main.py + static/index.html · 可视化服务"]
        PATH["path.py · 加权 Dijkstra"]
        FLOW["flow.py · 流表下发与重算"]
        RESTC["onos_async.py · 北向 aiohttp 客户端"]
        MAIN --> PATH
        MAIN --> FLOW
        CLI --> PATH
        RESTC --> MAIN
    end

    subgraph CTRL["控制平面 project/control_plane/"]
        ONOS["ONOS 2.7.0 控制器核心"]
        DELAY["delay_probing/ · com.synx.delay (0x88b5)"]
        GWARP["gateway_arp/ · com.synx.gwarp (0x0806)"]
        DELAY --> ONOS
        GWARP --> ONOS
    end

    subgraph DATA["数据平面 project/data_plane/"]
        MN["Mininet + 15 台 OVS 交换机 (OpenFlow 1.3, TCLink 真实时延)"]
    end

    DELAY -->|"北向 REST (:8181): /onos/delay/report & /links"| APP
    APP -->|"北向 REST (:8181): 触发探测 / POST 流表"| ONOS
    ONOS -->|"南向 OpenFlow (:6653): Packet-Out & FLOW_MOD"| MN
    MN -->|"南向 OpenFlow (:6653): Packet-In"| ONOS
```

---

## 三、文档导航

1. [01_架构设计与协作接口契约.md](file:///d:/Software-Defined-Networking/docs/01_架构设计与协作接口契约.md) — 三人分工、全部 `TODO` 清单、REST 契约与四终端联调 SOP。
2. [02_项目底层原理与答辩追问细节手册.md](file:///d:/Software-Defined-Networking/docs/02_项目底层原理与答辩追问细节手册.md) — `TCLink`、下三角满秩方程组、`(VLAN_VID, IN_PORT)` 零冲突、`PortNumber.IN_PORT`、`@Deactivate` 清理与双插件正交共存。
3. [03_下周链路时延答辩大纲与思维链.md](file:///d:/Software-Defined-Networking/docs/03_下周链路时延答辩大纲与思维链.md) — 按甲、乙、丙编排的 11 页 PPT 逐页大纲与真机演示步骤。

---

## 四、常用命令

```bash
# 1. 契约自检（无需启动 Mininet / ONOS）
python3 -m unittest discover -s project/data_plane/tests -p "test_*.py" -v
python3 -m unittest project/application_plane/tests/test_delay_contracts.py -v

# 2. 编译测时延插件（Maven）
cd project/control_plane/delay_probing && mvn -q -B clean install -Dmaven.test.skip=true

# 3. 终端 A：拉起随机 15 台 OVS 交换机与真实 TCLink 时延
sudo python3 -m project.data_plane --switches 15 --baseline-out /tmp/mininet_baseline.json

# 4. 终端 B：触发插件真实探测，拉取北向报告并打印答辩三段式输出 + 基线对比 + 选路对比
python3 project/application_plane/delay_cli.py --trigger --baseline /tmp/mininet_baseline.json --route-demo
```
