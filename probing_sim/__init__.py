"""基于控制器主动发包的随机拓扑构建与链路时延测量仿真包（SDN-new-version）。

本包采用「接口冻结、实现留白（TODO）」的协作方式：
- models.py:   全组共用的冻结数据结构与键规范（已实现，禁止修改）
- topology.py: 甲负责 —— 步骤 1 随机拓扑生成、底层 RTT 模拟、向 brain 导出带权图
- planner.py:  乙负责 —— 步骤 2 基于 BFS 生成树与基本环路的主动发包规划
- solver.py:   乙负责 —— 步骤 3 构建线性方程组并解算单条链路时延
- output.py:   丙负责 —— 步骤 4 答辩规范三段式输出与跳数/时延选路对比
- cli.py:      丙负责 —— 命令行入口与全流程串联
"""

from .models import (
    CONTROL_NODE,
    DEFAULT_SWITCH_COUNT,
    DelaySolveResult,
    EdgeKey,
    GroundTruthNetwork,
    ProbePacketSpec,
    ProbePlan,
    RTTMeasurement,
    TopologyGraph,
    dpid_to_switch,
    normalize_edge,
    switch_sort_key,
    switch_to_dpid,
)

__all__ = [
    "CONTROL_NODE",
    "DEFAULT_SWITCH_COUNT",
    "EdgeKey",
    "switch_sort_key",
    "normalize_edge",
    "switch_to_dpid",
    "dpid_to_switch",
    "TopologyGraph",
    "GroundTruthNetwork",
    "ProbePacketSpec",
    "ProbePlan",
    "RTTMeasurement",
    "DelaySolveResult",
]
