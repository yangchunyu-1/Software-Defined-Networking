"""支持使用 `python3 -m project.data_plane` 直接启动随机 Mininet 拓扑。"""

from .mininet_runner import main

if __name__ == "__main__":
    raise SystemExit(main())
