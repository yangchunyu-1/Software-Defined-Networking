"""数据平面（Data Plane）—— Mininet + OVS 15 交换机随机拓扑构建与运行。

职责边界（严格解耦）：
- 本包不导入 application_plane 或 control_plane 中的任何代码；
- 只负责随机生成连通且带环路的 15 交换机拓扑规格，并用 Mininet TCLink 在 Linux 内核
  注入真实链路时延，通过 OpenFlow 1.3（:6653）连向远程 ONOS 控制器。
"""

from .topology_spec import (
    DEFAULT_SWITCH_COUNT,
    EdgeKey,
    RandomTopologySpec,
    dpid_to_switch,
    normalize_edge,
    switch_sort_key,
    switch_to_dpid,
)

__all__ = [
    "DEFAULT_SWITCH_COUNT",
    "EdgeKey",
    "RandomTopologySpec",
    "switch_sort_key",
    "normalize_edge",
    "switch_to_dpid",
    "dpid_to_switch",
]
