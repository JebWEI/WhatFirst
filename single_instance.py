"""单实例守卫：命名互斥量。

以前靠 QLocalSocket 在启动时抢连 250 毫秒，谁也没连上谁，于是两个实例都活着：
两个托盘图标、两个浮窗、两套提醒各弹各的 —— 用户看到的就是"提醒乱弹"。

命名互斥量是内核级原子的：同一时刻只有一个进程能拿到，进程退出（哪怕崩溃）
系统会自动释放，不存在上次说的 QLockFile 那种"残留锁把人挡在门外"的问题。
"""

from __future__ import annotations

import sys

MUTEX_NAME = "Local\\WhatFirst_SingleInstance"
ERROR_ALREADY_EXISTS = 183


class _Guard:
    """持有互斥量句柄。句柄一旦被回收互斥量就没了，所以必须挂在模块级。"""

    def __init__(self) -> None:
        self._handle = None
        self._acquired = False

    def acquire(self, name: str = MUTEX_NAME) -> bool:
        """返回 True 表示我是唯一实例；False 表示已经有一个在跑。

        非 Windows 平台直接放行，交给 QLocalServer 兜底 —— 这个程序本来也只有 Windows 版。
        """
        if sys.platform != "win32":
            self._acquired = True
            return True
        try:
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
            kernel32.CreateMutexW.restype = wintypes.HANDLE
            handle = kernel32.CreateMutexW(None, False, name)
            error = ctypes.get_last_error()
        except Exception:  # noqa: BLE001 - 拿不到守卫时宁可放行，也别让人打不开程序
            self._acquired = True
            return True

        if not handle:
            self._acquired = True
            return True
        # 句柄要留住，否则互斥量跟着句柄一起消失
        self._handle = handle
        self._acquired = error != ERROR_ALREADY_EXISTS
        return self._acquired

    @property
    def acquired(self) -> bool:
        return self._acquired


GUARD = _Guard()
