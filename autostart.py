"""开机自启动（Windows）：写当前用户的 Run 键，不需要管理员权限。

只做四件事：拼启动命令、读注册表、写、删。判断"到底开没开"以注册表为准，
不看配置文件 —— 用户手工清过注册表、或者把 exe 挪了位置，勾选框都会如实反映。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "WhatFirst"
HIDDEN_FLAG = "--minimized"


def supported() -> bool:
    return sys.platform.startswith("win")


def launch_command() -> str:
    """登录时执行的完整命令。路径整段加引号，空格和中文都不会切开。"""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" {HIDDEN_FLAG}'

    # 源码运行时用 pythonw.exe，否则会弹一个黑控制台跟着启动
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    runner = pythonw if pythonw.exists() else exe
    entry = Path(__file__).resolve().parent / "main.py"
    return f'"{runner}" "{entry}" {HIDDEN_FLAG}'


def _exe_of(command: str) -> str:
    text = command.strip()
    if text.startswith('"'):
        end = text.find('"', 1)
        if end > 0:
            return text[1:end]
    return text.split(" ")[0]


def registered_command(name: str = VALUE_NAME) -> str | None:
    if not supported():
        return None
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, name)
    except OSError:
        return None
    return str(value)


def is_enabled(name: str = VALUE_NAME) -> bool:
    """登记的必须是当前这份程序才算开着。

    换过目录或重新打包后旧路径会失效，这里返 False，让用户重新勾一次即自愈。
    """
    current = registered_command(name)
    if not current:
        return False
    mine = os.path.normcase(os.path.abspath(_exe_of(launch_command())))
    theirs = os.path.normcase(os.path.abspath(_exe_of(current)))
    return mine == theirs


def set_enabled(enabled: bool, name: str = VALUE_NAME) -> bool:
    """返回是否真的落到了注册表里。失败时调用方要保持界面与实际一致。"""
    if not supported():
        return False
    import winreg

    try:
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, launch_command())
            else:
                try:
                    winreg.DeleteValue(key, name)
                except FileNotFoundError:
                    pass
    except OSError:
        return False
    return is_enabled(name) == bool(enabled)
