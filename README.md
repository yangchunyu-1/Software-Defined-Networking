# 软件定义网络（SDN）课程项目

这是一个严格按 **SDN 三平面解耦** 组织的 **Mininet + ONOS 2.7.0 真实环境** 课程项目（同时保留纯 Python 离线仿真自测能力）。根目录仅保留 **`project/`**（全部项目代码）与 **`docs/`**（全部文档与实验资料）两个目录。

---

## 一、目录结构（三平面解耦）

```text
SDN/
├── README.md                                  # 项目总入口
├── project/                                   # 【全部代码】严格按 SDN 三平面拆分
│   ├── data_plane/                            # 1. 数据平面（Python · 甲负责）
│   │   ├── topology_spec.py                   #    冻结数据结构与 DPID 互转工具（已实现）
│   │   ├── topology_generator.py              #    15 交换机随机连通环图生成与基线导出（TODO · 甲）
│   │   ├── mininet_runner.py                  #    Mininet + OVS OpenFlow13 + TCLink 启动器（TODO · 甲）
│   │   └── tests/                             #    数据平面契约测试
│   ├── control_plane/                         # 2. 控制平面（ONOS 2.7.0 Java 插件 · 丙负责）
│   │   └── gateway_arp/                       #    一体化 OSGi 插件 com.synx.gwarp（已实现并真机跑通）
│   │       ├── pom.xml                        #      Maven OSGi WAB 打包配置（Web-ContextPath: /onos/gwarp）
│   │       ├── README.md                      #      插件编译、部署与 E4 / 主动探测实测记录
│   │       ├── src/main/java/com/synx/gwarp/  #      核心源码（ARP代答 / IPv4需求上报 / 0x88b5主动测时延 / REST）
│   │       ├── src/test/java/com/synx/gwarp/  #      JUnit 4 算法与规划单元测试
│   │       └── scripts/                       #      一键编译、部署、E4 抓包与 15 交换机真机探测验收脚本
│   └── application_plane/                     # 3. 应用平面（Python · 网络大脑与展示层）
│       ├── config.py                          #    统一环境与插件北向 REST 配置
│       ├── onos_async.py                      #    北向 aiohttp 异步客户端（含插件时延拉取 TODO · 甲）
│       ├── topo.py                            #    拓扑建模、快照 diff 与时延权重注入（TODO · 甲）
│       ├── path.py                            #    加权 Dijkstra 最短路算路（已实现 · 乙）
│       ├── flow.py                            #    流表下发、Make-Before-Break 断链重算（已实现 · 乙）
│       ├── delay_cli.py                       #    应用平面北向时延展示与选路对比独立 CLI（已实现 · 丙）
│       ├── main.py                            #    Sanic HTTP/WebSocket 服务与 5s 轮询主循环（已实现 · 丙）
│       ├── probing_sim/                       #    链路时延离线仿真与真机桥接包（output/cli/onos_bridge 已实现）
│       ├── static/                            #    前端拓扑可视化页面（index.html）
│       └── tests/                             #    单元、契约与端到端测试（含 samples/、tools/）
└── docs/                                      # 【全部文档与资料】与代码彻底分离
    ├── 01_架构设计与协作接口契约.md             # 协作契约与模块分工
    ├── 02_项目底层原理与答辩追问细节手册.md     # 底层原理与答辩高频追问
    ├── 03_下周链路时延答辩大纲与思维链.md       # 11 页 PPT 大纲与现场演示流程
    └── labs/                                  # 10 份课程实验指导书（.docx）
```

> **三平面解耦铁律**：`data_plane/`、`control_plane/`、`application_plane/` 互不直接 `import` 对方内部代码，仅通过南向 **OpenFlow 1.3 (`:6653`)** 与北向 **HTTP REST (`:8181`)** 交互。

---

## 二、三平面通信架构图

```mermaid
flowchart TB
    subgraph APP["应用平面 project/application_plane/"]
        CLI["delay_cli.py / probing_sim --real-onos · 三段式报告与选路对比"]
        MAIN["main.py + static/index.html · 可视化服务"]
        PATH["path.py · 加权 Dijkstra"]
        FLOW["flow.py · 流表下发与断链重算"]
        RESTC["onos_async.py · 北向 aiohttp 客户端"]
        MAIN --> PATH
        MAIN --> FLOW
        CLI --> PATH
        RESTC --> MAIN
    end

    subgraph CTRL["控制平面 project/control_plane/gateway_arp/"]
        ONOS["ONOS 2.7.0 控制器核心"]
        GWARP["com.synx.gwarp 一体化插件\n0x0806 网关ARP代答 | 0x0800 首包需求上报 | 0x88b5 主动测时延"]
        GWARP --> ONOS
    end

    subgraph DATA["数据平面 project/data_plane/ & Mininet"]
        MN["Mininet + 15 台 OVS 交换机 (OpenFlow 1.3, TCLink 真实时延)"]
    end

    GWARP -->|"北向 REST (:8181): /onos/gwarp/probe/run & /delays & /report"| APP
    APP -->|"北向 REST (:8181): 触发探测 / POST 流表"| ONOS
    ONOS -->|"南向 OpenFlow (:6653): Packet-Out (0x88b5) & FLOW_MOD"| MN
    MN -->|"南向 OpenFlow (:6653): Packet-In (0x88b5 / 0x0806 / 0x0800)"| ONOS
```

---

## 三、文档导航

1. [01_架构设计与协作接口契约.md](docs/01_架构设计与协作接口契约.md) — 三人分工、契约清单与联调流程。
2. [02_项目底层原理与答辩追问细节手册.md](docs/02_项目底层原理与答辩追问细节手册.md) — `TCLink`、下三角满秩方程组、`PortNumber.IN_PORT` 原路折返、`@Deactivate` 生命周期清理与正交拦截原理。
3. [03_下周链路时延答辩大纲与思维链.md](docs/03_下周链路时延答辩大纲与思维链.md) — 11 页答辩 PPT 逐页大纲与现场演示节奏。

---

## 四、常用命令

```bash
# 1. 离线契约自检（无需启动 Mininet / ONOS）
python3 -m unittest discover -s project/data_plane/tests -p "test_*.py" -v
python3 -m unittest project/application_plane/tests/test_delay_contracts.py -v
PYTHONPATH=project/application_plane python3 -m unittest project/application_plane/probing_sim/tests/test_contracts.py -v

# 2. 编译（含 JUnit 单测）并热部署控制平面 OSGi 插件（WSL 内执行）
cd project/control_plane/gateway_arp
bash scripts/01_build.sh
bash scripts/02_deploy.sh

# 3. 一键真机 15 交换机主动测时延验收（Mininet TCLink + ONOS 2.7.0）
SWITCHES=15 SEED=2026 ROUNDS=5 bash scripts/13_probe_delay.sh

# 4. 一键真机桥接闭环验收（probing_sim --real-onos --route-demo --verify）
SWITCHES=15 SEED=2026 ROUNDS=5 bash scripts/14_probing_sim_bridge.sh

# 5. 应用平面独立北向 CLI 演示（在 Mininet 拓扑运行时执行）
python3 project/application_plane/delay_cli.py --trigger --baseline /tmp/probing_sim_truth_15sw.json --route-demo
```
