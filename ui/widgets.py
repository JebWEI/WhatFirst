"""看板组件：任务行、象限卡、引导浮层。"""

from __future__ import annotations

from typing import Callable

from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from engine.domain.enums import Quadrant, TaskStatus
from engine.domain.guide import QuadrantGuide
from engine.domain.models import Task

from .theme import C, QUADRANT_COLOR

STATUS_HINT = {
    TaskStatus.PENDING: "",
    TaskStatus.RUNNING: "计时中",
    TaskStatus.PAUSED: "已中断",
    TaskStatus.DONE: "已完成",
    TaskStatus.DROPPED: "已放弃",
}


def fmt_minutes(seconds: int | float | None) -> str:
    if not seconds or seconds <= 0:
        return "0m"
    minutes = int(seconds) // 60
    hours, mins = divmod(minutes, 60)
    return f"{hours}h{mins:02d}m" if hours else f"{mins}m"


def fmt_clock(seconds: int) -> str:
    """倒计时显示。负数带 + 前缀，表示超时。"""
    sign = "+" if seconds < 0 else ""
    total = abs(int(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{sign}{hours:02d}:{minutes:02d}:{secs:02d}"


class TaskRow(QWidget):
    """一行任务。点圆钮开始/暂停，右键有完整操作。

    timing=False 用于周/月/年规划视图：没有计时按钮，也不显示实际用时——
    规划层只回答"要做什么"，不回答"花了多久"。
    """

    start_clicked = pyqtSignal(str)
    action_requested = pyqtSignal(str, str)  # (action, task_id)

    def __init__(
        self,
        task: Task,
        actual_seconds: int,
        is_current: bool,
        overdue_minutes: int | None = None,
        parent=None,
        timing: bool = True,
    ) -> None:
        super().__init__(parent)
        self.task_id = task.id
        self._task = task
        self._timing = timing
        self.setObjectName("TaskRow")
        self.setProperty("running", "true" if is_current else "false")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setCursor(Qt.ArrowCursor)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 5, 8, 5)
        root.setSpacing(3)

        top = QHBoxLayout()
        top.setSpacing(8)

        if timing:
            self.play = QPushButton("‖" if is_current else "▶")
            self.play.setObjectName("PlayBtn")
            self.play.setProperty("active", "true" if is_current else "false")
            self.play.setCursor(Qt.PointingHandCursor)
            self.play.setToolTip("暂停" if is_current else "开始计时")
            self.play.clicked.connect(lambda: self.start_clicked.emit(self.task_id))
            top.addWidget(self.play, 0, Qt.AlignVCenter)
        else:
            # 规划条目前面留一个小色点，保持与计时行相同的左缩进
            self.play = None
            dot = QLabel()
            dot.setFixedSize(7, 7)
            dot.setStyleSheet(f"background:{QUADRANT_COLOR[task.quadrant]};border-radius:3px;")
            dot.setToolTip(f"{task.scope.label}规划")
            top.addWidget(dot, 0, Qt.AlignVCenter)

        text_col = QVBoxLayout()
        text_col.setSpacing(1)
        text_col.setContentsMargins(0, 0, 0, 0)

        title_row = QHBoxLayout()
        title_row.setSpacing(5)

        if timing and task.start_time is not None:
            badge = QLabel(task.start_time.strftime("%H:%M"))
            badge.setObjectName("TimeBadge")
            badge.setProperty("due", "true" if overdue_minutes else "false")
            badge.setToolTip(
                f"计划 {task.start_time.strftime('%H:%M')} 开始"
                + (f"，已过点 {overdue_minutes} 分钟" if overdue_minutes else "")
            )
            title_row.addWidget(badge, 0, Qt.AlignVCenter)

        title = QLabel(task.title)
        title.setObjectName("TaskTitle")
        title.setProperty("running", "true" if is_current else "false")
        title.setProperty("done", "true" if task.status is TaskStatus.DONE else "false")
        title.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        title.setToolTip(task.title)
        title_row.addWidget(title, 1)

        if task.is_adhoc:
            tag = QLabel("临时")
            tag.setObjectName("AdhocTag")
            title_row.addWidget(tag, 0)

        text_col.addLayout(title_row)

        meta_parts = []
        if timing:
            if task.estimated_minutes:
                meta_parts.append(f"预估 {task.estimated_minutes}m")
            if actual_seconds:
                meta_parts.append(f"已用 {fmt_minutes(actual_seconds)}")
            if overdue_minutes:
                meta_parts.append(f"已到点 {fmt_minutes(overdue_minutes * 60)}")
        elif task.planned_day is not None:
            meta_parts.append(f"已排 {task.planned_day.month}/{task.planned_day.day}")
        if task.status in (TaskStatus.PAUSED, TaskStatus.DONE, TaskStatus.DROPPED):
            meta_parts.append(STATUS_HINT[task.status])
        if meta_parts:
            meta = QLabel("  ·  ".join(meta_parts))
            meta.setObjectName("TaskMeta")
            text_col.addWidget(meta)

        top.addLayout(text_col, 1)
        root.addLayout(top)

        self.progress: QProgressBar | None = None
        if timing and is_current and task.estimated_minutes:
            self.progress = QProgressBar()
            self.progress.setFixedHeight(2)
            self.progress.setTextVisible(False)
            self.progress.setRange(0, 1000)
            ratio = min(1000, int(actual_seconds / (task.estimated_minutes * 60) * 1000))
            self.progress.setValue(ratio)
            color = QUADRANT_COLOR[task.quadrant]
            self.progress.setStyleSheet(
                f"QProgressBar{{background:#2b323d;border:none;border-radius:1px;}}"
                f"QProgressBar::chunk{{background:{color};border-radius:1px;}}"
            )
            root.addWidget(self.progress)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = QMenu(self)
        menu.setStyleSheet(
            f"QMenu{{background:{C.SURFACE3};border:1px solid {C.BORDER};border-radius:8px;padding:5px;}}"
            f"QMenu::item{{padding:5px 22px 5px 14px;border-radius:5px;font-size:12px;}}"
            f"QMenu::item:selected{{background:{C.SURFACE4};}}"
        )
        menu.addAction("标记完成", lambda: self.action_requested.emit("done", self.task_id))
        menu.addAction("退回待办", lambda: self.action_requested.emit("reopen", self.task_id))
        menu.addAction("放弃", lambda: self.action_requested.emit("drop", self.task_id))
        menu.addSeparator()
        if self._timing:
            menu.addAction(
                "改日期 / 时刻…", lambda: self.action_requested.emit("schedule", self.task_id)
            )
            menu.addAction(
                "顺延到今天", lambda: self.action_requested.emit("carry", self.task_id)
            )
            menu.addAction(
                "补录 / 校正工时…",
                lambda: self.action_requested.emit("timelog", self.task_id),
            )
        else:
            # 规划层唯一的出口：落到具体某天，变成能计时的日任务
            menu.addAction(
                "排到某天…", lambda: self.action_requested.emit("plan:day", self.task_id)
            )
            menu.addAction(
                "改周期 / 象限…", lambda: self.action_requested.emit("schedule", self.task_id)
            )
        menu.addSeparator()
        move_menu = menu.addMenu("移动到象限")
        for quadrant in Quadrant:
            move_menu.addAction(
                quadrant.full_label,
                lambda q=quadrant: self.action_requested.emit(f"move:{int(q)}", self.task_id),
            )
        menu.addSeparator()
        menu.addAction("删除", lambda: self.action_requested.emit("delete", self.task_id))
        menu.exec_(event.globalPos())


class GuidePanel(QFrame):
    """点 i 后盖在卡片上的四象限提示。"""

    def __init__(self, guide: QuadrantGuide, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("GuidePanel")
        self.setVisible(False)
        color = QUADRANT_COLOR[guide.quadrant]

        layout = QVBoxLayout(self)
        layout.setContentsMargins(13, 9, 13, 8)
        layout.setSpacing(2)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        title = QLabel(guide.metaphor)
        title.setObjectName("GuideTitle")
        head.addWidget(title)
        head.addStretch(1)
        code = QLabel(guide.quadrant.code)
        code.setStyleSheet(
            f"color:{C.DIM};font-size:10px;border:1px solid {C.BORDER};"
            "border-radius:4px;padding:0 4px;"
        )
        head.addWidget(code)
        layout.addLayout(head)

        action = QLabel(guide.action)
        action.setObjectName("GuideAction")
        action.setStyleSheet(f"color:{color};font-size:11px;")
        layout.addWidget(action)

        layout.addSpacing(3)
        for item in guide.items:
            row = QLabel(f"·  {item}")
            row.setObjectName("GuideItem")
            layout.addWidget(row)

        layout.addStretch(1)

        foot = QLabel(f"建议投入 {guide.target_text}　{guide.footnote}")
        foot.setObjectName("GuideFoot")
        layout.addWidget(foot)


class QuadrantCard(QFrame):
    add_requested = pyqtSignal(int, str, int)      # quadrant, title, minutes
    start_requested = pyqtSignal(str)
    task_action = pyqtSignal(str, str)             # action, task_id
    guide_toggled = pyqtSignal(int)

    def __init__(self, guide: QuadrantGuide, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("QuadCard")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.guide = guide
        self.quadrant = guide.quadrant
        self._plan_mode = False
        color = QUADRANT_COLOR[self.quadrant]

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)

        # ---- 头部 ----
        head = QFrame()
        head.setObjectName("QuadHead")
        head.setAttribute(Qt.WA_StyledBackground, True)
        head.setFixedHeight(38)
        hbox = QHBoxLayout(head)
        hbox.setContentsMargins(14, 0, 8, 0)
        hbox.setSpacing(8)

        dot = QLabel()
        dot.setFixedSize(7, 7)
        dot.setStyleSheet(f"background:{color};border-radius:2px;")
        hbox.addWidget(dot)

        name = QLabel(self.quadrant.full_label)
        name.setObjectName("QuadName")
        hbox.addWidget(name)

        hint = QLabel(guide.hint)
        hint.setStyleSheet(f"color:{C.MUTE};font-size:10px;")
        hbox.addWidget(hint, 1)

        self.summary = QLabel("")
        self.summary.setStyleSheet(f"color:{C.MUTE};font-size:10px;")
        hbox.addWidget(self.summary)

        self.info_btn = QPushButton("i")
        self.info_btn.setFixedSize(16, 16)
        self.info_btn.setCursor(Qt.PointingHandCursor)
        self.info_btn.setToolTip("查看这个象限的填写提示")
        self.info_btn.setStyleSheet(
            f"QPushButton{{border:1px solid #39414f;border-radius:8px;color:#7b8698;"
            f"font-size:10px;font-weight:700;background:transparent;padding:0;}}"
            f"QPushButton:hover{{border-color:{color};color:#fff;background:{color};}}"
        )
        self.info_btn.clicked.connect(lambda: self.guide_toggled.emit(int(self.quadrant)))
        hbox.addWidget(self.info_btn)

        self._layout.addWidget(head)

        # ---- 任务列表 ----
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self.list_host = QWidget()
        self.list_layout = QVBoxLayout(self.list_host)
        self.list_layout.setContentsMargins(5, 5, 5, 5)
        self.list_layout.setSpacing(1)
        self.list_layout.addStretch(1)
        self.scroll.setWidget(self.list_host)

        # ---- 引导面板与任务列表互斥切换 ----
        self.guide_panel = GuidePanel(guide)
        self.guide_scroll = QScrollArea()
        self.guide_scroll.setWidgetResizable(True)
        self.guide_scroll.setFrameShape(QFrame.NoFrame)
        self.guide_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.guide_scroll.setWidget(self.guide_panel)

        self.mid = QStackedWidget()
        self.mid.addWidget(self.scroll)
        self.mid.addWidget(self.guide_scroll)
        self._layout.addWidget(self.mid, 1)

        # ---- 填写提示行 ----
        hint_bar = QFrame()
        hint_bar.setObjectName("GuideHint")
        hint_bar.setAttribute(Qt.WA_StyledBackground, True)
        hb = QHBoxLayout(hint_bar)
        hb.setContentsMargins(12, 5, 11, 4)
        hb.setSpacing(6)
        mark = QLabel()
        mark.setFixedSize(5, 5)
        mark.setStyleSheet(f"background:{color};border-radius:1px;")
        hb.addWidget(mark)
        text = QLabel(f"例：{guide.example}")
        text.setObjectName("GuideHintText")
        hb.addWidget(text, 1)
        target = QLabel(f"建议 {guide.target_text}")
        target.setObjectName("GuideHintText")
        hb.addWidget(target)
        self._layout.addWidget(hint_bar)

        # ---- 添加行 ----
        add_bar = QFrame()
        add_bar.setObjectName("AddBar")
        add_bar.setAttribute(Qt.WA_StyledBackground, True)
        ab = QHBoxLayout(add_bar)
        ab.setContentsMargins(10, 6, 9, 7)
        ab.setSpacing(6)

        self.input = QLineEdit()
        self.input.setPlaceholderText("添加任务…")
        self.input.returnPressed.connect(self._submit)
        ab.addWidget(self.input, 1)

        self.minutes = QSpinBox()
        self.minutes.setRange(0, 600)
        self.minutes.setSingleStep(5)
        self.minutes.setValue(self._default_minutes())
        self.minutes.setFixedWidth(52)
        self.minutes.setAlignment(Qt.AlignRight)
        self.minutes.setToolTip("预计耗时（分钟），可留 0")
        ab.addWidget(self.minutes)

        self.unit = QLabel("m")
        self.unit.setStyleSheet(f"color:{C.MUTE};font-size:10px;")
        ab.addWidget(self.unit)

        add_btn = QPushButton("+")
        add_btn.setFixedSize(24, 24)
        add_btn.setCursor(Qt.PointingHandCursor)
        add_btn.setStyleSheet(
            f"QPushButton{{background:{C.SURFACE3};border:none;border-radius:6px;"
            f"color:{C.DIM};font-size:15px;padding:0;}}"
            f"QPushButton:hover{{background:{color};color:#fff;}}"
        )
        add_btn.clicked.connect(self._submit)
        ab.addWidget(add_btn)

        self._layout.addWidget(add_bar)

    # ---------------- 数据 ----------------
    def set_tasks(
        self,
        rows: list[tuple[Task, int, bool, int | None]],
        total_minutes: int | None = None,
        timing: bool = True,
        summary: str | None = None,
    ) -> None:
        if summary is not None:
            self.summary.setText(summary)
        elif rows and timing:
            self.summary.setText(f"{len(rows)} 项 · {total_minutes or 0}m")
        elif rows:
            self.summary.setText(f"{len(rows)} 项")
        else:
            self.summary.setText("")
        self._clear()

        if not rows:
            empty = QLabel("（这个象限还空着）")
            empty.setAlignment(Qt.AlignCenter)
            empty.setStyleSheet(f"color:{C.MUTE};font-size:11px;padding:12px 0;")
            self.list_layout.insertWidget(self.list_layout.count() - 1, empty)
            return

        current_row: TaskRow | None = None
        for task, actual, is_current, overdue in rows:
            row = TaskRow(task, actual, is_current, overdue, timing=timing)
            row.start_clicked.connect(self.start_requested)
            row.action_requested.connect(self.task_action)
            self.list_layout.insertWidget(self.list_layout.count() - 1, row)
            if is_current:
                current_row = row

        if current_row is not None:
            # 正在计时的任务滚到列表顶部，下面还能看到后续两项
            QTimer.singleShot(
                0,
                lambda: self.scroll.verticalScrollBar().setValue(max(0, current_row.y() - 6)),
            )

    def set_plan_mode(self, plan: bool) -> None:
        """周/月/年视图：规划不估时，把耗时输入藏起来。"""
        self._plan_mode = plan
        self.minutes.setVisible(not plan)
        self.unit.setVisible(not plan)
        self.input.setPlaceholderText("添加一条规划…" if plan else "添加任务…")

    def _clear(self) -> None:
        while self.list_layout.count() > 1:
            item = self.list_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                # 只 deleteLater 的话，控件要等事件循环才消失，这一帧会留在原地，
                # 换领域/换日期时表现为"旧任务和新任务叠在一起"。先藏再摘再删。
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

    # ---------------- 交互 ----------------
    def _submit(self) -> None:
        title = self.input.text().strip()
        if not title:
            self.input.setFocus()
            return
        minutes = 0 if self._plan_mode else self.minutes.value()
        self.add_requested.emit(int(self.quadrant), title, minutes)
        self.input.clear()
        self.input.setFocus()

    def toggle_guide(self, show: bool) -> None:
        self.mid.setCurrentIndex(1 if show else 0)
        self.info_btn.setText("×" if show else "i")

    @property
    def guide_visible(self) -> bool:
        return self.mid.currentIndex() == 1

    def _default_minutes(self) -> int:
        return {Quadrant.Q1: 30, Quadrant.Q2: 60, Quadrant.Q3: 15, Quadrant.Q4: 20}[self.quadrant]


WEEKDAY = "一二三四五六日"


class DayChip(QFrame):
    """未来 N 天速览里的一格。显示当天有几项、要花多久。"""

    clicked = pyqtSignal(object)   # date

    def __init__(self, row: dict, today, selected: bool, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("DayChip")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setProperty("selected", "true" if selected else "false")
        self.setCursor(Qt.PointingHandCursor)
        self._day = row["day"]

        box = QVBoxLayout(self)
        box.setContentsMargins(9, 6, 9, 5)
        box.setSpacing(2)

        day = row["day"]
        if day == today:
            name_text = f"今天 · {day.month}/{day.day}"
        elif (day - today).days == 1:
            name_text = f"明天 · {day.month}/{day.day}"
        else:
            name_text = f"周{WEEKDAY[day.weekday()]} · {day.month}/{day.day}"

        name = QLabel(name_text)
        name.setObjectName("DayName")
        box.addWidget(name)

        if row["total"] == 0:
            meta_text = "空"
        elif row["open"] == 0:
            meta_text = f"{row['total']} 项 · 已完成"
        else:
            meta_text = f"{row['open']} 项 · {fmt_minutes(row['open_minutes'] * 60)}"
        meta = QLabel(meta_text)
        meta.setObjectName("DayMeta")
        meta.setProperty("busy", "true" if row["open"] else "false")
        box.addWidget(meta)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self._day)


class WeekStrip(QFrame):
    """看板顶部的一排未来日期。点一下切到那天。"""

    day_selected = pyqtSignal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("WeekStrip")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(62)

        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(18, 7, 18, 8)
        self._layout.setSpacing(6)
        self._chips: list[DayChip] = []

    def set_days(self, rows: list[dict], today, selected) -> None:
        # 必须立刻从布局里摘掉：deleteLater 要等事件循环，期间新 chip 会挤在同一行
        while self._layout.count():
            item = self._layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self._chips.clear()

        for row in rows:
            chip = DayChip(row, today, row["day"] == selected)
            chip.clicked.connect(self.day_selected)
            self._layout.addWidget(chip, 1)
            self._chips.append(chip)
