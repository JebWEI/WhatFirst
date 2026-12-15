"""界面启动与托盘。只接收已经装配好的引擎，不创建存储。

真正的装配在 bootstrap.py —— 那是全项目唯一知道所有层的地方。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Callable

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPixmap
from PyQt5.QtNetwork import QLocalServer, QLocalSocket
from PyQt5.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from engine.api import Engine
from single_instance import GUARD

from .main_window import MainWindow
from .theme import QSS

SERVER_NAME = "WhatFirstInstance"


def _notify_existing(attempts: int = 1, wait_ms: int = 250) -> bool:
    """已有实例在跑就把它叫到前台。返回 True 表示本次不必启动。

    多试几次是必须的：后启动的那个可能正好撞上前一个还没把 QLocalServer 建起来，
    只连一次就放弃的话，两套提醒会一起弹（这正是之前"提醒很频繁"的真实原因）。
    """
    for index in range(max(1, attempts)):
        socket = QLocalSocket()
        socket.connectToServer(SERVER_NAME)
        if socket.waitForConnected(wait_ms):
            socket.write(b"show")
            socket.flush()
            socket.waitForBytesWritten(wait_ms)
            socket.disconnectFromServer()
            return True
        if index + 1 < attempts:
            time.sleep(0.1)
    return False


def make_icon() -> QIcon:
    """程序内画图标，省掉一个外部资源文件。"""
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)

    path = QPainterPath()
    path.addRoundedRect(4, 4, 56, 56, 14, 14)
    painter.fillPath(path, QColor("#4d9cf5"))

    painter.setPen(QColor("#ffffff"))
    face = QFont("Segoe UI")
    face.setPixelSize(34)
    face.setBold(True)
    painter.setFont(face)
    painter.drawText(pix.rect(), Qt.AlignCenter, "W")
    painter.end()
    return QIcon(pix)


def build_tray(app: QApplication, window: MainWindow, icon: QIcon) -> QSystemTrayIcon:
    tray = QSystemTrayIcon(icon, app)
    tray.setToolTip("WhatFirst · 先做重要的事")

    menu = QMenu()
    menu.setStyleSheet(
        "QMenu{background:#232833;border:1px solid #282e39;border-radius:8px;padding:5px;}"
        "QMenu::item{padding:6px 24px 6px 14px;border-radius:5px;font-size:12px;color:#e7ebf3;}"
        "QMenu::item:selected{background:#2b323d;}"
        "QMenu::separator{height:1px;background:#282e39;margin:4px 6px;}"
    )
    menu.addAction("显示主窗口", window.show_and_raise)
    menu.addSeparator()
    menu.addAction("暂停 / 继续", window.toggle_pause)
    menu.addAction("结束当前任务", window.finish_current)
    menu.addSeparator()
    menu.addAction("打开当月台账", window.open_report)
    menu.addAction("生成台账", window.write_report_now)
    menu.addSeparator()
    menu.addAction("退出", window.really_quit)

    tray.setContextMenu(menu)
    tray.activated.connect(
        lambda reason: window.show_and_raise()
        if reason in (QSystemTrayIcon.DoubleClick, QSystemTrayIcon.Trigger)
        else None
    )
    tray.show()
    return tray


def run(
    engine: Engine,
    data_dir: Path,
    report_name: str,
    start_hidden: bool = False,
    on_backup: Callable[[], str] | None = None,
    startup_note: str = "",
) -> int:
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)
    app.setApplicationName("WhatFirst")
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(QSS)

    # 单实例判定交给内核互斥量，原子、进程退出自动释放。
    # 抢不到就尽力把已有窗口叫到前台；叫不动说明它正在退出，再抢一次。
    if not GUARD.acquire():
        _notify_existing(attempts=25, wait_ms=120)
        if not GUARD.acquire():
            return 0

    icon = make_icon()
    app.setWindowIcon(icon)

    window = MainWindow(engine)
    window.set_paths(str(data_dir), report_name)
    window.backup_handler = on_backup
    if startup_note:
        window.status_ok.setText(startup_note)

    # 走到这里说明确定没有活实例，可以放心清掉崩溃残留的 server 名
    QLocalServer.removeServer(SERVER_NAME)
    server = QLocalServer(app)
    server.listen(SERVER_NAME)

    def on_new_connection() -> None:
        conn = server.nextPendingConnection()
        if conn is not None:
            conn.waitForReadyRead(100)
            conn.disconnectFromServer()
        window.show_and_raise()

    server.newConnection.connect(on_new_connection)
    app._single_instance_server = server  # noqa: SLF001 - 保住引用，防止被回收

    tray = build_tray(app, window, icon)
    window.hidden_to_tray.connect(
        lambda: tray.showMessage(
            "WhatFirst", "已退到托盘，浮窗继续计时。双击托盘图标可恢复窗口。", icon, 3000
        )
    )

    if start_hidden:
        # 开机自启：只留在托盘，不说话。用户点托盘图标才开窗。
        window.hide()
        tray.showMessage(
            "WhatFirst", "已在托盘后台待命，双击图标打开。", icon, 2500
        )
    else:
        window.show()
    return app.exec_()
