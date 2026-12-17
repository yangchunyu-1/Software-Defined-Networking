# SDN 链路时延探测与选路可视化前端 (`project/frontend`)

零外部依赖的图形化控制台，将本项目的数据平面拓扑生成、控制平面 `ProbeMeasurer` 主动探测时延、应用平面 Dijkstra 最短路径规划与数据流展示集成到同一页面。

## 文件说明

- `index.html`：主界面结构（左侧命令行参数面板、中间交互式 SVG 拓扑画布与等效 CLI 预览、右侧探测与数据流面板）
- `styles.css`：深色风格样式表（零外网依赖，断网可直接打开）
- `sdn-engine.js`：前端内置算法引擎（随机连通带环拓扑生成、BFS 生成树与 `M+1` 满秩探测规划、最小二乘法方程求解、加权/跳数 Dijkstra、力导向排版）
- `app.js`：画布交互控制器（拖拽节点、点击两交换机增链、选中链路删除并自动重测、手动选定 ONOS 接入交换机 `Sc`、探测包回放与最短路数据包流向动画）
- `server.py`：纯 Python 3 标准库静态服务 + 真机 ONOS REST 桥接代理

## 启动方式

### 方式 1：直接打开（离线仿真演示）
直接在浏览器中打开 `project/frontend/index.html` 即可体验全部交互功能（随机生成 `n` 台交换机、增删链路、指定 `Sc`、`ProbeMeasurer` 探测、Dijkstra 选路与发包数据流动画）。

### 方式 2：启动本地服务（同时支持离线仿真与真机 ONOS 桥接）
```bash
python3 project/frontend/server.py --port 8080
```
然后访问 `http://127.0.0.1:8080`。如需连接 WSL / Docker 中的真实 ONOS 控制平面插件（`com.synx.gwarp`），在页面顶部切换至 **「真机 ONOS 桥接」** 模式即可。
