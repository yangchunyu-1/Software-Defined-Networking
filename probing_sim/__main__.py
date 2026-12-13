"""支持使用 `python3 -m probing_sim` 直接运行演示入口。"""

from .cli import run_demo

if __name__ == "__main__":
    raise SystemExit(run_demo())
