"""打包成单个 exe。

用法：myenv/Scripts/python.exe build.py
产物：dist/WhatFirst.exe
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
BUILD = ROOT / "build"
DATA = DIST / "data"
DATA_SAFE = ROOT / "_dist_data_keep"


def _stash_data() -> bool:
    """把 dist/data 先挪出去。

    PyInstaller 打包前要清空 dist，而用户的库就在 dist/data 里。
    以前每次打包都要手工备份恢复，漏一次就是数据没了 —— 这里做成自动的。
    """
    if not DATA.exists():
        return False
    if DATA_SAFE.exists():
        shutil.rmtree(DATA_SAFE, ignore_errors=True)
    shutil.move(str(DATA), str(DATA_SAFE))
    print(f"已暂存用户数据：{DATA_SAFE}")
    return True


def _restore_data() -> None:
    if not DATA_SAFE.exists():
        return
    DATA.parent.mkdir(parents=True, exist_ok=True)
    if DATA.exists():
        shutil.rmtree(DATA, ignore_errors=True)
    shutil.move(str(DATA_SAFE), str(DATA))
    count = len(list(DATA.glob("*")))
    print(f"用户数据已恢复：{DATA}  （{count} 个文件/目录）")


def main() -> int:
    icon = ROOT / "assets" / "icon.ico"
    if not icon.exists():
        subprocess.run([sys.executable, str(ROOT / "tools" / "make_icon.py")], check=True)

    stashed = _stash_data()
    for folder in (DIST, BUILD):
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=True)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "WhatFirst",
        "--icon",
        str(icon),
        "--exclude-module",
        "matplotlib",
        "--exclude-module",
        "pandas",
        "--exclude-module",
        "numpy",
        "--exclude-module",
        "scipy",
        "--exclude-module",
        "torch",
        "--exclude-module",
        "vtk",
        "--exclude-module",
        "PIL",
        str(ROOT / "main.py"),
    ]
    print(" ".join(cmd))
    try:
        result = subprocess.run(cmd, cwd=str(ROOT))
        if result.returncode != 0:
            return result.returncode

        exe = DIST / "WhatFirst.exe"
        if exe.exists():
            size = exe.stat().st_size / 1024 / 1024
            print(f"\n打包完成：{exe}  ({size:.1f} MB)")
        return 0
    finally:
        # 打包失败也要把数据放回去，否则一次失败的构建就把库带走了
        if stashed:
            _restore_data()


if __name__ == "__main__":
    raise SystemExit(main())
