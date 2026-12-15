# 丙 · 答辩实验包（L4 部署 / 交互 / 生命周期）

> 你负责的是问题树里 **L4「我们的插件」的部署与交互**，验收只看四张图和一条对照数据：
> **能证明插件装得进去、抢得到处理器位置、block 得住、卸得干净。**

---

## 0. 先看结论：你要交的东西只有 5 项

| 编号 | 实验 | 你要证明的那句话 | 证据（落在 `~/sdn-evidence/`） | 判据（怎么算过） |
|---|---|---|---|---|
| **P1** | 打出 `.oar` 并装进 ONOS | 插件是独立 bundle，热插拔，不动 ONOS 源码 | `GET /applications/com.synx.gwarp` 的输出 | 返回 `state=ACTIVE`；`onos> apps -s` 里能看到 |
| **E4-1a** | `tier=0` 代答网关 ARP | 我的处理器**第一个**看到包，答完 `block()`，后面的 fwd 没机会泛洪 | `tier0_logs.txt` + `tier0_h2.pcap` | h1 收到 reply 且 `sender=00:00:00:00:00:fa`；**h2 侧 0 条** ARP 请求 |
| **E4-1b** | `tier=3` 对照 | 优先级一降，同一个包就**必然**先被 fwd 泛洪 | `tier3_logs.txt` + `tier3_h2.pcap` | h2 侧 **≥1 条** ARP 请求；h1 仍收到 reply |
| **E4-2** | 正交性 | 网关 IP 归我答、同网段主机 IP 归 proxyarp 答，互不覆盖 | `orth_gw_*` 与 `orth_host_*` 两对文件 | 两组 `sender MAC` 不同（`…:fa` vs `…:02`）；两组里 h2 都**没收到**请求 |
| **S4-f** | 连续重装两次 | `@Deactivate` 真的 `removeProcessor` + `cancelPackets` 了 | `delta_life_a/b/c.txt` | 每轮发包只出现**1 个** id；停用后 `priority=60000` 规则归零 |

一句话逻辑：**E4-1 证明「位置能抢」，E4-2 证明「职责不重」，S4-f 证明「卸载不留垃圾」。**

---

## 1. 环境状态（2026-11-28 实测）

| 项 | 状态 | 说明 |
|---|---|---|
| WSL `Ubuntu-24.04` | 已就绪 | Mininet `mn`、`ovs-vsctl`、`python3` 都在 |
| JDK / Maven | 已装 | `openjdk-11.0.31` + `maven 3.9.9`；必须是 **11**，17 以上 bnd 会报 class version |
| Docker Desktop | 已启动 | `onosproject/onos:2.7.0` 容器在跑，8181 / 6653 / 8101 已映射 |
| 插件编译 | 已验证 | `gwarp-1.0.oar` 可产出，`app.xml name=com.synx.gwarp` 校验通过 |
| 插件安装 | 已验证 | REST 装入后 `state=ACTIVE`，日志有 `[GwArp][实例id] ACTIVE ... director(0)` |
| 数据面 | **未验证** | 交换机上线后的 punt 规则、代答、block、tier 对照都没跑过 |

**换一台机器或重装 WSL 后**，前四项会归零，按第 2 节从第 1 步走一遍即可；仓库里已带 `pom.xml`，不需要再联网拉 archetype。

跑一条命令就能看到当前缺什么：

```bash
cd /mnt/d/SDN/labs-osgi
bash scripts/00_check_env.sh
```

---

## 2. 你需要依次敲的命令（7 步）

以下全部在 **WSL 的 Ubuntu-24.04** 里执行，不要用 Windows 的 PowerShell。

### 第 1 步 · 补编译链（本机已完成，换机器才需要）

> 当前这台已装好 JDK 11 + Maven 3.9.9，可跳过本步直接到第 3 步。以下是新环境的做法。

```bash
sudo apt update
sudo apt install -y openjdk-11-jdk maven iputils-arping tcpdump
java -version    # 期望看到 11.x
mvn -v           # 期望看到 Apache Maven 3.x + Java 11
```

> 为什么必须是 11：ONOS 2.7 的 `onos-maven-plugin` / bnd 在 JDK 17+ 上常报 `Unsupported class file major version`。不要图省事用 25。

### 第 2 步 · 起 ONOS（Docker Desktop 需先手动启动）

Docker Desktop 起来后，在 WSL 里：

```bash
docker images | grep onos          # 先看有没有现成镜像
docker run -d --name onos \
  -p 8181:8181 -p 6653:6653 -p 8101:8101 \
  onosproject/onos:2.7.0           # 没有镜像会自动 pull，约 1GB，耐心等
docker logs -f onos                # 看到 "ONOS is ready" 后 Ctrl-C
```

然后把 `proxyarp` 和 `fwd` 激活（答辩要的是"原生在跑、插件插进去"）：

```bash
export ONOS_USER=onos ONOS_PASS=rocks     # 若你的 ONOS 是 aexue/yqvdn 就改这里
for a in org.onosproject.fwd org.onosproject.proxyarp; do
  curl -s -u $ONOS_USER:$ONOS_PASS -X POST \
    http://127.0.0.1:8181/onos/v1/applications/$a/active -o /dev/null -w "$a %{http_code}\n"
done
```

> **最容易踩的坑**：Mininet 在 `Ubuntu-24.04`，ONOS 在 Docker Desktop 的另一个 WSL 发行版里，两边 **`127.0.0.1` 不是同一台机器**。
> 如果 `00_check_env.sh` 报 6653 不通，就在 WSL 里取 Windows 主机 IP 再导出：
> ```bash
> export ONOS_HOST=$(ip route show default | awk 'NR==1{print $3}')
> ```

### 第 3 步 · 生成骨架并编译（首次约 5~10 分钟，在拉依赖）

```bash
cd /mnt/d/SDN/labs-osgi
bash scripts/01_build.sh
```

脚本做三件事：把仓库里的 `gwarp/pom.xml` 和 `GwArpComponent.java` 复制到 `~/gwarp/gwarp` → 对齐 `onos.app.name` → `mvn clean install` 打出 `.oar`。

`pom.xml` 已随仓库提交，所以 **clone 下来即可编译**，不需要先跑 `onos-create-app` 生成骨架（旧版本才需要联网拉 archetype；仓库里没有 pom 时脚本会自动回退到那条路径）。首次编译仍然要联网下载 ONOS 依赖，之后走 `~/.m2` 缓存，十几秒完成。

**最后会打印 `app.xml <name>`，必须是 `com.synx.gwarp`**。不一致就别往下走——否则装进去的应用名和代码里 `registerApplication()` 对不上，REST 激活会 404。

### 第 4 步 · 装进 ONOS

```bash
bash scripts/02_deploy.sh
```

期望看到：

```
   POST   -> 201
   state=ACTIVE
-- (b) 交换机上的 ARP 上送规则
   priority=60000  appId=org.onosproject.core  treat=NOAction;CONTROLLER   ← 关键
```

**为什么 `appId` 是 `org.onosproject.core` 而不是我的应用名**：`requestPackets()` 装的流表归内核，这是 ONOS 的设计（实验书 3.1.3 原话）。答辩被问到这句就能解释为什么 `/flows` 里按 appId 分组看不到"我的规则"。

此步若还没有交换机上线，(b) 会是空的——先把第 5 步的拓扑起来，再回来看。

### 第 5 步 · 采集 E4-1（两轮对照，自动跑）

```bash
bash scripts/10_e41.sh
```

它会：`tier=0` 编译部署 → 起拓扑 `arping 10.0.0.254` → 抓 h2 侧 pcap → 改成 `tier=3` 重编译部署 → 再抓一轮 → 恢复 `tier=0` → 打印判定。

期望末行：

```
E4-1：PASS 5 / FAIL 0
```

判定依据：`tier0_h2.pcap` 为空、`tier3_h2.pcap` 至少 1 条 ARP 请求，两条同时成立才记 PASS。

### 第 6 步 · 采集 E4-2（正交性）

```bash
bash scripts/11_e42.sh
```

期望：

```
  组A 网关10.0.0.254 : reply=3 sender=00:00:00:00:00:fa  h2看到请求=0
  组B 主机10.0.0.2   : reply=3 sender=00:00:00:00:00:02  h2看到请求=0
E4-2：PASS 5 / FAIL 0
```

这两行就是"正交"的全部证据：**同一个 h1、同一个交换机，问不同 IP，回包的 sender 换了人，而目标主机两次都没被打扰。**

### 第 7 步 · S4-f 生命周期

```bash
bash scripts/12_lifecycle.sh
```

期望：三轮的实例 id 各不相同，且每轮日志里**只有 1 个** id；停用后 `priority=60000` 的规则数归 0。

---

## 3. 证据放哪、怎么命名

所有 pcap / 日志 / dump-flows 落在 `~/sdn-evidence/`（可用 `export EVID=...` 改）：

```
tier0_h1_arping.txt     tier0 的 arping 原始输出（含 sender MAC）
tier0_h2.pcap           tier0 时 h2 侧抓到的 ARP（应为空流量）
tier0_flows.txt         该轮的 OVS 流表快照
tier0_logs.txt          该轮的 GwArp 日志
tier3_*                 同上，tier=3 的对照
orth_gw_*               组 A（网关 IP）
orth_host_*             组 B（同网段主机 IP）
delta_life_a/b/c.txt    重装后每轮的日志增量（用来看实例 id）
```

以上文件全部由脚本自动落盘，**不要手工改名**——判据脚本是按这些名字读的。

---

## 4. 答辩口径（三句话，背下来）

1. **位置不是改别人代码改出来的，是 `addProcessor(processor, PacketProcessor.director(n))` 那个参数定的。** 我放在 0，就排在 `proxyarp(1)`、`fwd(2)` 前面；降到 3，同一个包就一定先被 fwd 泛洪——这一正一反两组抓包就是证据。
2. **`block()` 只拦后面，不撤销前面。** 所以判据不能只看"我答了"，要看"后面那位有没有动"：h2 侧收不到请求，才说明 fwd 真的没泛洪。
3. **卸载不是把 bundle 停了就完事。** `requestPackets` 装的规则归 core，不会随应用卸载自动清；所以 `@Deactivate` 里 `removeProcessor` 和 `cancelPackets` 必须成对。重装两次后日志里只剩一个实例 id，就是这个成对关系生效的直接证据。

---

## 5. 卡住时的对照表

| 现象 | 原因 | 处理 |
|---|---|---|
| 激活返回 404 | 用了 `/activate` | 正确路径是 `/applications/{name}/active` |
| `/flows` 里找不到我的规则 | 按 appId 过滤了 | `requestPackets` 的规则归 `org.onosproject.core`，按 priority=60000 找 |
| REST 返回 **502**（带 `Proxy-Connection` 头） | 机器配了 `http_proxy`，`curl 127.0.0.1` 也被代理接管 | 脚本已统一用 `--noproxy '*'`；手动 `curl` 时也要加，否则会误判成"ONOS 没起" |
| `tier=0` 时 h2 仍收到请求 | fwd 也装了一条更高优先级的 punt，或 tier 没改成功 | 看 `02_deploy.sh` 输出的 priority；确认源码里 `"processorTier=0"` |
| 组 B 的 h2 收到了请求 | proxyarp 没代答（h2 还没进 host store） | 拓扑预热次数不够，`--warm 5` 重跑，或先 `h1 ping h2` 一次 |
| Mininet 连不上 6653 | `ONOS_HOST` 用了 `127.0.0.1`，但 ONOS 在 Docker Desktop | `export ONOS_HOST=$(ip route show default \| awk 'NR==1{print $3}')` |
| `mvn` 报 bnd / class version 错 | JDK 不是 11 | `sudo update-alternatives --config java` 选 11，再 `mvn clean install` |
| 日志抓不到 | 脚本找不到容器名或 karaf 路径 | `export ONOS_LOG_FILE=/home/<你>/onos/karaf/log/karaf.log` |
| `docker exec onos /root/onos/bin/onos "apps -s -a"` 无任何输出 | 该脚本是 **ssh 包装**，镜像里没装 ssh 客户端，连接失败后静默退出 | 改用 karaf client 的批处理模式：`printf "apps -s -a\n" \| docker exec -i onos /root/onos/apache-karaf-4.2.9/bin/client -h 127.0.0.1 -a 8101 -u onos -p rocks -b` |
| `mvn` 报 `SSL peer shut down incorrectly` / `Non-resolvable parent POM` | Maven 不读 `http_proxy` 环境变量，直连 Central 被掐 | 在 `~/.m2/settings.xml` 里补 `<proxies>`（WSL 里代理是 `127.0.0.1:7897` 这种） |
| 容器 `curl http://172.17.0.1:8000` 返回 `000` | Docker Desktop(WSL2) 的 `172.17.0.1` 是 **VM 内的** docker0 网关，不是 Windows 宿主 | 用 `host.docker.internal`，实测 200（见 §7） |

---

## 6. 实测进度（2026-11-28 实测，别把没跑的当跑过）

**已跑通，有产物有日志：**

| 环节 | 证据 |
|---|---|
| 编译 | `mvn clean install` 通过，产出 `target/gwarp-1.0.oar`（10535 B） |
| OSGi 打包 | oar 内 `app.xml name=com.synx.gwarp`；jar 内 `OSGI-INF/com.synx.gwarp.GwArpComponent.xml` + `.cfgdef`，`Service-Component` 指向它 |
| 安装 | `POST /applications?activate=true` → 200，2 秒内 `state=ACTIVE` |
| 组件激活 | 日志 `[GwArp][d150210a] ACTIVE appId={id=177, name=com.synx.gwarp} punt=eth_type=0x0806/priority=60000 processor=director(0) gatewayIps=[10.0.0.254, 10.0.1.254]` |

**还没跑通，一条数据面证据都没有**（Mininet 那一步还没执行）：

- 交换机上线后 `priority=60000` 的 punt 规则是否真的到位
- `arping 10.0.0.254` 是否真的被本插件代答
- `block()` 之后 h2 是否真的收不到请求
- tier=0 / tier=3 的对照、E4-2 正交性、重装唯一性

跑的时候证据会自动落到 `~/sdn-evidence/`，别等跑完再补——ARP 是瞬时行为，窗口过去了就只能重跑。

**不要为了凑 PASS 改判据**：`10_e41.sh` 里 `q0 -eq 0` 和 `q3 -ge 1` 是一对，缺任何一边这个实验就没证明力，宁可如实标"未复现"。

---

## 7. 需求上报（插件 → 应用层大脑）

插件在 ARP 代答之外多了一条职责：从 **IPv4 首包**识别「h1 想和 h3 通信」，异步 POST 给大脑，
大脑算路后经北向 REST 下发流表。两条职责在代码里是两个内部类（`ArpResponder` / `DemandReporter`），
ARP 的行为一字未改。

### 7.1 前置事实（2026-12-03 实测，不是推测）

| 编号 | 结论 | 实测方式 |
|---|---|---|
| R1 | **通**：容器 → `host.docker.internal:8000` 返回 `200` | `docker exec onos curl -s -m 3 -o /dev/null -w '%{http_code}' http://host.docker.internal:8000/api/state` |
| R1' | **不通**：`172.17.0.1:8000` 返回 `000` | Docker Desktop 的 docker0 网关在 VM 内，到不了宿主 |
| R2 | IPv4 punt 用 `REACTIVE` = **priority 5**（大脑转发流表是 40000，5 < 40000 才只在首包上送） | ONOS 2.7.0 源码 `PacketPriority` |
| R3 | 大脑对未学到的主机返回 **404 + `{"ok":false,"error":"unknown_host"}`** | `curl -X POST /api/route -d '{"src":"10.0.0.99","dst":"10.0.0.98"}'` |

### 7.2 契约

```
POST {brainUrl}/api/route
Content-Type: application/json

{"src":"10.0.0.1","dst":"10.0.0.4","both":true,"source":"auto"}
```

`source:"auto"` 是标记字段，大脑当前忽略它；写它是为了让日志能区分「人工注册」和「自动上报」。

### 7.3 配置项（都有默认值，可 `config:property-set` 改）

| key | 默认 | 说明 |
|---|---|---|
| `brainUrl` | `http://host.docker.internal:8000` | 容器看宿主的地址；换网络环境必须改这里 |
| `demandTtlMs` | `3000` | 同一对 IP 的去重窗口 |
| `demandEnabled` | `true` | 关掉会连 IPv4 punt 一起撤，首包不再进控制器 |

改法（运行中生效，不用重装）：

```bash
printf "config:property-set -a com.synx.gwarp brainUrl http://host.docker.internal:8000\n" \
  | docker exec -i onos /root/onos/apache-karaf-4.2.9/bin/client -h 127.0.0.1 -a 8101 -u onos -p rocks -b
```

### 7.4 三条设计约束（都对应一次踩坑）

1. **`process()` 里不做阻塞 IO**：HTTP 全丢给单线程池（有界队列 64，满了丢弃并记一条日志）。
   `process()` 同步跑在 OpenFlow 连接线程上，一次 500ms 超时就能拖住整台交换机的消息处理。
2. **不调用 `block()`**：这个包本来就会被丢（没有流表），丢包不是插件的职责；抢处置权只会影响其他 app。
   ICMP 会重传，大脑通常在 200ms 内把流表装好，首包丢失属正常。
3. **去重键是 `(src,dst,proto)`，不是五元组**：TCP 源端口每次重连都变，用五元组会把「每次建连」
   当成「新需求」刷屏；而且大脑流表匹配字段本来就不含端口。

### 7.5 怎么验证

```bash
# 1) punt 规则在、优先级 5
curl -s --noproxy '*' -u karaf:karaf http://127.0.0.1:8181/onos/v1/flows | python -m json.tool | grep -A2 '"priority": 5'
# 2) 清流表后 h1 ping h3，看插件日志
printf "log:tail\n" | docker exec -i onos ... | grep DEMAND-SENT
# 3) 大脑侧应出现 source=auto 的 /api/route 请求，随后 /flows 多出 priority=40000 的一对
```


---

## 8. 主动发包链路时延测量拓展（真机 Mininet + ONOS 2.7.0 实测）

为支持在真实 Mininet + ONOS 环境直接完成「15 台随机连通交换机主动发包（`Packet-Out`）链路时延测量」，插件在同一 bundle（`com.synx.gwarp`）中新增了与 ARP（`0x0806`）、IPv4（`0x0800`）完全正交的第三条职责 `ProbeMeasurer`（实验以太网类型 `0x88b5`）：

1. **职责正交**：单一 `InternalPacketProcessor` 在入口第一行记录 `System.nanoTime()`，按 `EtherType` 分流 `0x88b5` / `0x0806` / `0x0800`，探测帧在匹配 `SYNX` 魔数后立即调用 `context.block()`，绝不触发泛洪或干扰网关 ARP 代答与首包需求上报。
2. **真机 OpenFlow 1.3 数据面机制**：
   - 从 `DeviceService` 与 `LinkService` 读取在线交换机与双向 `ACTIVE` 链路（保留真实物理端口号 `sport/dport`）；
   - 随机（或按参数）选定单点探测进出交换机 `Sc`，按 **BFS 生成树 + 基本环路** 构造 `K = M + 1` 条探测路径；
   - 批量预装临时探测流表（`priority=55000`，树叶原路折返显式使用 OpenFlow 保留虚端口 `PortNumber.IN_PORT`，标定包使用 `PortNumber.TABLE` -> `punt()`），探测完成后在 `finally` 中同步清空（`0` 残留）；
   - 执行 1 轮 OVS 内核快径（megaflow）预热 + `rounds` 轮计时采样取中位数，用路径差值法解算全网单跳时延并输出真实端口带权图 `brainGraph`。
   - 树边时延为子节点与父节点的往返 RTT 之差除以 2。非树边时延为环路 RTT 减去两端节点各自往返 RTT 的一半。仅当解算链路集合与拓扑一致时返回成功，solvedLinks 为已解算链路数，numLinks 为总链路数。
   - scripts/topo_probe.py 将每条链路的估计值与 Mininet TCLink 设定值比较，取绝对误差的平均值（MAE），写入验收 JSON 的 meanAbsErrorMs。ONOS 单独运行时没有设定值。
3. **北向 REST 接口（挂载于 `/onos/gwarp/*`，端口 `8181`）**：
   - `GET  /onos/gwarp/status`：插件实例状态与最近一次探测摘要
   - `POST /onos/gwarp/probe/run`：触发真机主动探测并返回解算 JSON（可选参数 `controllerSwitch`、`seed`、`rounds`、`timeoutMs`）
   - `GET  /onos/gwarp/probe/delays`：供应用平面 `brain/` 拉取最新链路时延与真实端口带权图 `brainGraph`
   - `GET  /onos/gwarp/probe/report`：直接返回答辩三段式纯文本报告
4. **一键真机验收命令（WSL 内执行）**：
   ```bash
   cd /mnt/d/SDN/labs-osgi
   bash scripts/01_build.sh
   bash scripts/02_deploy.sh
   SWITCHES=15 SEED=2026 ROUNDS=5 bash scripts/13_probe_delay.sh
   ```
   **2026-12-13 实测结果（15 台 OVS 交换机、25 条 `TCLink` 物理链路、26 个探测包）**：
   旧版数据仅供参考。相对 Linux `tc netem` 设定真值的全网 **平均绝对误差 `MAE = 0.074 ms`**（最大误差 `0.336 ms`），探测结束后 `0x88b5` 临时流表残留数为 `0`。
