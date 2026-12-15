"""两个桌面浮层：常驻倒计时浮窗、右下角提醒卡。

都是无边框 + 置顶 + 不进任务栏（Qt.Tool），关掉主窗后依然存在。
"""

from __future__ import annotations

from PyQt5.QtCore import QPoint, QRect, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from engine.domain.models import Reminder, TimerState

from .theme import C, QUADRANT_COLOR, font, rgba
from .widgets import fmt_clock


def _round_rect(widget: QWidget, radius: int, fill: str, border: str, alpha: int = 245) -> None:
    """统一的圆角卡片背景。"""
    painter = QPainter(widget)
    painter.setRenderHint(QPainter.Antialiasing)
    color = QColor(fill)
    color.setAlpha(alpha)
    path = QPainterPath()
    path.addRoundedRect(1, 1, widget.width() - 2, widget.height() - 2, radius, radius)
    painter.fillPath(path, color)
    painter.setPen(QPen(QColor(border), 1))
    painter.drawPath(path)


class CountdownOverlay(QWidget):
    """桌面常驻倒计时。位置用 QSettings 记住，下次在原地出现。

    embedded=True 时它只是一个普通子控件，用来在「桌面与提醒」页里做真实预览。
    """

    pause_clicked = pyqtSignal()
    stop_clicked = pyqtSignal()
    position_changed = pyqtSignal(QPoint)

    def __init__(self, parent=None, embedded: bool = False) -> None:
        super().__init__(parent)
        self.embedded = embedded
        if not embedded:
            self.setWindowFlags(
                Qt.FramelessWindowHint
                | Qt.WindowStaysOnTopHint
                | Qt.Tool
                | Qt.NoDropShadowWindowHint
            )
            self.setWindowTitle("WhatFirst 计时")
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedSize(252, 112)
        self._drag_offset: QPoint | None = None
        self._overdue = False
        self._state: TimerState | None = None
        self._remaining = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(15, 13, 14, 12)
        root.setSpacing(0)

        head = QHBoxLayout()
        head.setSpacing(7)
        self.dot = QLabel()
        self.dot.setFixedSize(6, 6)
        self.dot.setStyleSheet(f"background:{C.OK};border-radius:3px;")
        head.addWidget(self.dot)

        self.title = QLabel("")
        self.title.setStyleSheet("font-size:11px;color:#b8c4d6;font-weight:600;")
        head.addWidget(self.title, 1)

        self.quad = QLabel("")
        self.quad.setStyleSheet(
            f"font-size:9px;color:#7d8ca3;border:1px solid #33415a;"
            "border-radius:4px;padding:0 4px;"
        )
        head.addWidget(self.quad)
        root.addLayout(head)

        self.clock = QLabel("00:00:00")
        self.clock.setFont(font(27, bold=True, mono=True))
        self.clock.setStyleSheet("color:#f2f6fc;")
        root.addWidget(self.clock)

        self.bar = QProgressBar()
        self.bar.setFixedHeight(3)
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 1000)
        self.bar.setStyleSheet(
            "QProgressBar{background:#28303d;border:none;border-radius:1px;}"
            f"QProgressBar::chunk{{background:{C.Q2};border-radius:1px;}}"
        )
        root.addWidget(self.bar)

        foot = QHBoxLayout()
        foot.setContentsMargins(0, 7, 0, 0)
        self.sub = QLabel("")
        self.sub.setStyleSheet("font-size:10px;color:#7d8ca3;")
        foot.addWidget(self.sub, 1)

        self.pause_btn = self._icon_button("‖", "暂停")
        self.pause_btn.clicked.connect(self.pause_clicked)
        foot.addWidget(self.pause_btn)

        self.stop_btn = self._icon_button("✓", "结束并记录")
        self.stop_btn.clicked.connect(self.stop_clicked)
        foot.addWidget(self.stop_btn)

        root.addLayout(foot)

    def _icon_button(self, text: str, tip: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setFixedSize(22, 22)
        btn.setToolTip(tip)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setStyleSheet(
            "QPushButton{background:rgba(255,255,255,0.06);border:none;border-radius:6px;"
            "color:#8d97a8;font-size:11px;padding:0;}"
            "QPushButton:hover{background:rgba(255,255,255,0.16);color:#fff;}"
        )
        return btn

    # ---------------- 刷新 ----------------
    def update_state(self, state: TimerState, remaining: int) -> None:
        self._state = state
        self._remaining = remaining
        self.title.setText(state.title)
        self.title.setToolTip(state.title)
        self.quad.setText(state.quadrant.code)
        self.clock.setText(fmt_clock(remaining))
        self._overdue = remaining < 0

        if state.is_paused:
            self.dot.setStyleSheet(f"background:{C.MUTE};border-radius:3px;")
            self.sub.setText(f"已暂停 · 已投入 {fmt_clock(state.elapsed_seconds)}")
        elif state.planned_minutes is None:
            self.sub.setText("正计时（未设预估）")
        elif self._overdue:
            self.sub.setText(f"已超预估 {fmt_clock(abs(remaining))}")
        else:
            self.sub.setText(
                f"已投入 {fmt_clock(state.elapsed_seconds)} · 预计 {state.planned_minutes} 分钟"
            )

        if state.planned_minutes:
            total = state.planned_minutes * 60
            ratio = 0 if total <= 0 else min(1000, int(state.elapsed_seconds / total * 1000))
            self.bar.setValue(ratio)
            chunk = C.Q1 if self._overdue else QUADRANT_COLOR[state.quadrant]
            self.bar.setStyleSheet(
                "QProgressBar{background:#28303d;border:none;border-radius:1px;}"
                f"QProgressBar::chunk{{background:{chunk};border-radius:1px;}}"
            )
        else:
            self.bar.setValue(0)

        self.update()

    # ---------------- 绘制 ----------------
    def paintEvent(self, event) -> None:  # noqa: N802
        fill = "#2a1a1e" if self._overdue else "#1c2431"
        border = "#5a2c30" if self._overdue else "#33415a"
        _round_rect(self, 13, fill, border)
        super().paintEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self.embedded or event.button() != Qt.LeftButton:
            return
        self._drag_offset = event.globalPos() - self.frameGeometry().topLeft()
        event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self.embedded or self._drag_offset is None:
            return
        if event.buttons() & Qt.LeftButton:
            self.move(event.globalPos() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self.embedded or self._drag_offset is None:
            return
        self._drag_offset = None
        self.position_changed.emit(self.pos())


class ReminderToast(QWidget):
    """右下角提醒卡。30 秒后自动收起，底部细条就是那个倒计时。"""

    start_clicked = pyqtSignal(str)
    snooze_clicked = pyqtSignal()
    open_requested = pyqtSignal(str)

    def __init__(self, parent=None, embedded: bool = False) -> None:
        super().__init__(parent)
        self.embedded = embedded
        if not embedded:
            self.setWindowFlags(
                Qt.FramelessWindowHint
                | Qt.WindowStaysOnTopHint
                | Qt.Tool
                | Qt.NoDropShadowWindowHint
            )
            self.setWindowTitle("WhatFirst 提醒")
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedSize(332, 132)

        self._task_id: str | None = None
        self._remaining_ms = 30_000
        self._total_ms = 30_000
        self._tick = QTimer(self)
        self._tick.setInterval(100)
        self._tick.timeout.connect(self._on_tick)

        root = QVBoxLayout(self)
        root.setContentsMargins(15, 12, 14, 0)
        root.setSpacing(0)

        head = QHBoxLayout()
        self.kind = QLabel("下一个任务")
        self.kind.setStyleSheet("font-size:10px;color:#8fa0bb;letter-spacing:0.6px;")
        head.addWidget(self.kind)
        head.addStretch(1)
        self.qtag = QLabel("Q2")
        self.qtag.setStyleSheet(
            "font-size:9px;padding:1px 6px;border-radius:4px;background:#16263c;"
            "color:#8dc0f5;border:1px solid #294867;"
        )
        head.addWidget(self.qtag)
        close = QPushButton("×")
        close.setFixedSize(16, 16)
        close.setCursor(Qt.PointingHandCursor)
        close.setStyleSheet(
            "QPushButton{background:transparent;border:none;color:#5b6474;font-size:13px;padding:0;}"
            "QPushButton:hover{color:#fff;}"
        )
        close.clicked.connect(self.dismiss)
        head.addWidget(close)
        root.addLayout(head)

        self.title = QLabel("")
        self.title.setStyleSheet("font-size:14px;font-weight:600;padding-top:2px;")
        root.addWidget(self.title)

        self.meta = QLabel("")
        self.meta.setStyleSheet("font-size:11px;color:#8d97a8;padding-top:1px;")
        root.addWidget(self.meta)

        root.addSpacing(6)
        actions = QHBoxLayout()
        actions.setSpacing(7)
        self.go = QPushButton("开始")
        self.go.setObjectName("Primary")
        self.go.setCursor(Qt.PointingHandCursor)
        self.go.setStyleSheet(
            f"QPushButton{{background:{C.ACCENT};border:1px solid #3b86dd;border-radius:8px;"
            "color:#fff;font-size:12px;font-weight:600;padding:5px 0;}}"
            "QPushButton:hover{background:#5aa5f7;}"
        )
        self.go.clicked.connect(self._on_go)
        actions.addWidget(self.go, 1)

        self.later = QPushButton("稍后 5 分钟")
        self.later.setCursor(Qt.PointingHandCursor)
        self.later.setStyleSheet(
            f"QPushButton{{background:#232b38;border:none;border-radius:8px;color:#c3ccd9;"
            "font-size:12px;padding:5px 0;}}"
            "QPushButton:hover{background:#2c3747;}"
        )
        self.later.clicked.connect(self._on_later)
        actions.addWidget(self.later, 1)
        root.addLayout(actions)

        root.addStretch(1)

        self.progress = QProgressBar()
        self.progress.setFixedHeight(2)
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1000)
        self.progress.setValue(1000)
        self.progress.setStyleSheet(
            "QProgressBar{background:#232b38;border:none;}"
            f"QProgressBar::chunk{{background:{C.ACCENT};}}"
        )
        root.addWidget(self.progress)

    # ---------------- 展示 ----------------
    def show_reminder(self, reminder: Reminder, display_seconds: int = 30) -> None:
        self.fill(reminder)

        if self.embedded:
            # 页面里的预览不自动收起，否则用户还没看清就没了
            self.progress.setValue(1000)
            self.show()
            return

        self._remaining_ms = display_seconds * 1000
        self._total_ms = max(1, self._remaining_ms)
        self.progress.setValue(1000)
        self._reposition()
        self.show()
        self.raise_()
        self._tick.start()

    def fill(self, reminder: Reminder) -> None:
        """只填内容，不决定显示策略。预览与真弹窗共用。"""
        self._task_id = reminder.task_id
        color = QUADRANT_COLOR[reminder.quadrant]
        self.qtag.setText(
            f"{reminder.quadrant.code} {reminder.quadrant.label}"
        )
        self.qtag.setStyleSheet(
            f"font-size:9px;padding:1px 6px;border-radius:4px;"
            f"background:{rgba(color, 0.14)};color:{color};border:1px solid {rgba(color, 0.4)};"
        )

        if reminder.is_current:
            self.kind.setText("当前任务")
            self.title.setText(reminder.title)
            if reminder.remaining_seconds is None:
                self.meta.setText(f"已投入 {fmt_clock(reminder.elapsed_seconds or 0)}（未设预估）")
            elif reminder.remaining_seconds < 0:
                self.meta.setText(f"已超预估 {fmt_clock(abs(reminder.remaining_seconds))}")
            else:
                self.meta.setText(
                    f"已投入 {fmt_clock(reminder.elapsed_seconds or 0)}"
                    f" · 剩余 {fmt_clock(reminder.remaining_seconds)}"
                )
            self.go.setText("继续")
        else:
            self.kind.setText("下一个任务")
            self.title.setText(reminder.title)
            if reminder.planned_minutes:
                self.meta.setText(f"预计 {reminder.planned_minutes} 分钟 · 现在开始")
            else:
                self.meta.setText("尚未估时 · 现在开始")
            self.go.setText("开始")

    def _reposition(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        area: QRect = screen.availableGeometry()
        self.move(area.right() - self.width() - 22, area.bottom() - self.height() - 22)

    def _on_tick(self) -> None:
        self._remaining_ms -= 100
        if self._remaining_ms <= 0:
            self.dismiss()
            return
        self.progress.setValue(int(self._remaining_ms / self._total_ms * 1000))

    def _on_go(self) -> None:
        if self.embedded:
            return
        if self._task_id:
            self.start_clicked.emit(self._task_id)
        self.dismiss()

    def _on_later(self) -> None:
        if self.embedded:
            return
        self.snooze_clicked.emit()
        self.dismiss()

    def dismiss(self) -> None:
        self._tick.stop()
        if not self.embedded:
            self.hide()

    def paintEvent(self, event) -> None:  # noqa: N802
        _round_rect(self, 13, "#1e2532", "#35425a")
        super().paintEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and self._task_id:
            self.open_requested.emit(self._task_id)
