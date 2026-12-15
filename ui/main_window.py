"""主窗口：四象限看板 + 统计 + 桌面与提醒 + 设置，外加浮窗与提醒的调度。"""

from __future__ import annotations

import sys
from datetime import date, datetime, timedelta

from PyQt5.QtCore import QDate, QPoint, QSettings, Qt, QTime, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QIcon, QPalette, QTextCharFormat
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QCalendarWidget,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTimeEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from engine.api import Engine
from engine.domain.enums import Domain, PoolStatus, Quadrant, TaskStatus
from engine.domain.models import PoolItem, Reminder, Task, TimerState
from engine.domain.period import Period, PeriodRange, range_of, shift_anchor
from engine.services.timer_service import STALE_HEARTBEAT

import autostart
from version import VERSION_LABEL

from .overlay import CountdownOverlay, ReminderToast
from .pages import DisplayPage, SettingsPage, StatsPage
from .pool import PoolDialog, PoolPage
from .theme import C, DIALOG_QSS, FONT
from .timelog import TimeLogDialog
from .widgets import QuadrantCard, WeekStrip, fmt_clock, fmt_minutes

WEEKDAY = "一二三四五六日"

# 页面索引。散落成魔法数字的话，改一次侧栏就得全局搜。
PAGE_BOARD = 0
PAGE_POOL = 1
PAGE_DISPLAY = 2
PAGE_STATS = 3
PAGE_SETTINGS = 4


class AdhocDialog(QDialog):
    """临时任务：一条标题 + 落哪个象限 + 预计多少分钟。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("临时任务")
        self.setMinimumWidth(360)
        self.setStyleSheet(
            f"QDialog{{background:{C.SURFACE};}}"
            f"QLabel{{color:{C.TEXT2};font-size:12px;}}"
            f"QLineEdit{{background:{C.SURFACE2};border:1px solid {C.BORDER};"
            f"border-radius:7px;padding:6px 8px;color:{C.TEXT};}}"
            f"QComboBox{{background:{C.SURFACE2};border:1px solid {C.BORDER};"
            f"border-radius:7px;padding:5px 8px;color:{C.TEXT};}}"
            f"QComboBox QAbstractItemView{{background:{C.SURFACE3};color:{C.TEXT};"
            f"border:1px solid {C.BORDER};selection-background-color:{C.SURFACE4};}}"
            f"QSpinBox{{background:{C.SURFACE2};border:1px solid {C.BORDER};"
            f"border-radius:7px;padding:5px 6px;color:{C.TEXT};}}"
            f"QPushButton{{background:{C.SURFACE2};border:1px solid {C.BORDER};"
            f"border-radius:7px;padding:6px 14px;color:{C.TEXT};}}"
            f"QPushButton:hover{{background:{C.SURFACE3};}}"
        )

        form = QFormLayout(self)
        form.setContentsMargins(18, 16, 18, 16)
        form.setSpacing(10)

        self.title = QLineEdit()
        self.title.setPlaceholderText("被谁打断的？要做什么？")
        form.addRow("任务", self.title)

        self.quadrant = QComboBox()
        for quadrant in Quadrant:
            self.quadrant.addItem(quadrant.full_label, int(quadrant))
        form.addRow("象限", self.quadrant)

        self.minutes = QSpinBox()
        self.minutes.setRange(0, 600)
        self.minutes.setValue(15)
        form.addRow("预计", self.minutes)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("加入")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

        self.title.setFocus()

    def values(self) -> tuple[str, Quadrant, int]:
        return (
            self.title.text().strip(),
            Quadrant(self.quadrant.currentData()),
            self.minutes.value(),
        )


class TaskDialog(QDialog):
    """新建/修改任务：标题、象限、日期、计划时刻、预计耗时。

    日期是这里的主角 —— 提前把任务排到某一天，看板切过去就能看到。
    周/月/年规划用同一个对话框，只留标题、象限、归属、周期：规划不排时刻、不估时。
    """

    def __init__(
        self,
        parent=None,
        task: Task | None = None,
        day: date | None = None,
        quadrant: Quadrant | None = None,
        domain: Domain = Domain.WORK,
        scope: Period | str = Period.DAY,
    ) -> None:
        super().__init__(parent)
        self._task = task
        self._scope = task.scope if task else Period.parse(scope)
        planning = self._scope is not Period.DAY
        self._planning = planning

        if task:
            self.setWindowTitle(f"修改{self._scope.label}规划" if planning else "修改任务")
        else:
            self.setWindowTitle(f"添加{self._scope.label}规划" if planning else "安排任务")
        self.setMinimumWidth(380)
        self.setStyleSheet(DIALOG_QSS)

        form = QFormLayout(self)
        form.setContentsMargins(18, 16, 18, 14)
        form.setSpacing(10)

        self.title = QLineEdit()
        self.title.setPlaceholderText("这一周要推进什么？" if planning else "要做什么？")
        if task:
            self.title.setText(task.title)
        form.addRow("任务", self.title)

        self.quadrant = QComboBox()
        for item in Quadrant:
            self.quadrant.addItem(item.full_label, int(item))
        if task:
            self.quadrant.setCurrentIndex(int(task.quadrant) - 1)
        elif quadrant is not None:
            self.quadrant.setCurrentIndex(int(quadrant) - 1)
        else:
            self.quadrant.setCurrentIndex(1)   # 默认 Q2：重要不紧急
        form.addRow("象限", self.quadrant)

        self.domain = QComboBox()
        for each in Domain:
            self.domain.addItem(each.label, str(each))
        current_domain = task.domain if task else domain
        self.domain.setCurrentIndex(1 if current_domain is Domain.LIFE else 0)
        form.addRow("归属", self.domain)

        self.date = QDateEdit()
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat("yyyy-MM-dd")
        self.date.setDate(QDate.fromString(
            (task.day if task else (day or date.today())).isoformat(), "yyyy-MM-dd"
        ))
        form.addRow(
            {"day": "日期", "week": "所属周", "month": "所属月", "year": "所属年"}[str(self._scope)],
            self.date,
        )

        time_row = QWidget()
        tr = QHBoxLayout(time_row)
        tr.setContentsMargins(0, 0, 0, 0)
        tr.setSpacing(8)
        self.time = QTimeEdit()
        self.time.setDisplayFormat("HH:mm")
        self.time.setTime(QTime(9, 0) if not task or not task.start_time else QTime(
            task.start_time.hour, task.start_time.minute
        ))
        tr.addWidget(self.time)
        self.no_time = QCheckBox("不指定时刻")
        self.no_time.setChecked(not (task and task.start_time))
        self.no_time.setChecked(self.no_time.isChecked() or planning)
        self.no_time.stateChanged.connect(lambda: self.time.setEnabled(not self.no_time.isChecked()))
        self.time.setEnabled(not self.no_time.isChecked())
        tr.addWidget(self.no_time)

        self.minutes = QSpinBox()
        self.minutes.setRange(0, 600)
        self.minutes.setSingleStep(5)
        self.minutes.setValue(task.estimated_minutes if task and task.estimated_minutes else 60)
        self.minutes.setSuffix(" 分钟")
        self.minutes.setAlignment(Qt.AlignRight)

        if planning:
            # 规划层只回答"做什么"，时刻与耗时留到落到具体某天时再定
            self.time.setEnabled(False)
            note = QLabel("选这个周期里的任意一天即可，保存后自动归到该周/月/年。规划不计时、不进统计；要动手做时右键「排到某天」。")
        else:
            form.addRow("开始", time_row)
            form.addRow("预计", self.minutes)
            note = QLabel("日期可点右侧箭头用日历选。指定后这一天会出现在看板顶部那排日期里。")
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{C.MUTE};font-size:10px;")
        form.addRow(note)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("保存")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

        self.title.setFocus()
        self.title.selectAll()

    def values(self) -> dict:
        return {
            "title": self.title.text().strip(),
            "quadrant": Quadrant(self.quadrant.currentData()),
            "domain": Domain(self.domain.currentData()),
            "day": self.date.date().toPyDate(),
            "start_time": None
            if self._planning or self.no_time.isChecked()
            else self.time.time().toPyTime(),
            "minutes": 0 if self._planning else self.minutes.value(),
            "scope": self._scope,
        }


class DayPickerDialog(QDialog):
    """日历弹窗。有任务的日子加粗高亮，点一下就跳过去。"""

    def __init__(self, current: date, counts: dict[date, int], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("选择日期")
        self.setStyleSheet(DIALOG_QSS)
        self.setMinimumWidth(340)

        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(8)

        self.calendar = QCalendarWidget()
        self.calendar.setGridVisible(False)
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        # 自带表头是它自己拿 palette 画的，QSS 无效，索性关掉自己画一行
        self.calendar.setHorizontalHeaderFormat(QCalendarWidget.NoHorizontalHeader)
        self.calendar.setSelectedDate(QDate(current.year, current.month, current.day))

        # 星期表头是日历自己用 palette 画的，QSS 管不到，必须显式给调色板
        palette = self.calendar.palette()
        palette.setColor(QPalette.Window, QColor(C.SURFACE2))
        palette.setColor(QPalette.WindowText, QColor(C.DIM))
        palette.setColor(QPalette.Base, QColor(C.SURFACE2))
        palette.setColor(QPalette.Text, QColor(C.TEXT2))
        palette.setColor(QPalette.Button, QColor(C.SURFACE2))
        palette.setColor(QPalette.ButtonText, QColor(C.TEXT))
        palette.setColor(QPalette.Highlight, QColor(C.ACCENT))
        palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))
        self.calendar.setPalette(palette)

        # 星期表头由内部 QTableView 用 Window 角色绘制，得单独改它
        view = self.calendar.findChild(QAbstractItemView, "qt_calendar_calendarview")
        if view is not None:
            inner = view.palette()
            inner.setColor(QPalette.Window, QColor(C.SURFACE2))
            inner.setColor(QPalette.Base, QColor(C.SURFACE2))
            inner.setColor(QPalette.Text, QColor(C.TEXT2))
            inner.setColor(QPalette.WindowText, QColor(C.DIM))
            inner.setColor(QPalette.Highlight, QColor(C.ACCENT))
            inner.setColor(QPalette.HighlightedText, QColor("#ffffff"))
            view.setPalette(inner)

        fmt = QTextCharFormat()
        fmt.setFontWeight(QFont.Bold)
        fmt.setForeground(QColor(C.ACCENT))
        for day, total in counts.items():
            fmt.setToolTip(f"{total} 项任务")
            self.calendar.setDateTextFormat(QDate(day.year, day.month, day.day), fmt)

        self.calendar.clicked.connect(lambda _: self.accept())

        week = QWidget()
        wl = QHBoxLayout(week)
        wl.setContentsMargins(6, 2, 6, 2)
        wl.setSpacing(0)
        for index, name in enumerate("一二三四五六日"):
            label = QLabel(name)
            label.setAlignment(Qt.AlignCenter)
            color = C.Q1 if index >= 5 else C.MUTE
            label.setStyleSheet(f"color:{color};font-size:10px;")
            wl.addWidget(label, 1)
        box.addWidget(week)
        box.addWidget(self.calendar)

        # 上下月按钮默认是系统绿色圆箭头，和深色主题不搭，换成文字箭头
        for name, glyph in (("qt_calendar_prevmonth", "‹"), ("qt_calendar_nextmonth", "›")):
            button = self.calendar.findChild(QToolButton, name)
            if button is not None:
                button.setIcon(QIcon())
                button.setText(glyph)
                button.setStyleSheet(
                    f"QToolButton{{color:{C.DIM};font-size:18px;font-weight:600;"
                    "background:transparent;border:none;padding:0 6px;}"
                    f"QToolButton:hover{{color:#ffffff;}}"
                )

        hint = QLabel("蓝色加粗的日子已有安排")
        hint.setStyleSheet(f"color:{C.MUTE};font-size:10px;")
        box.addWidget(hint)

    def selected(self) -> date:
        return self.calendar.selectedDate().toPyDate()


class MainWindow(QWidget):
    hidden_to_tray = pyqtSignal()

    def __init__(self, engine: Engine, parent=None) -> None:
        super().__init__(parent)
        self.engine = engine
        self._settings = QSettings("WhatFirst", "WhatFirst")
        self._active_guide: int | None = None
        self._drag_offset: QPoint | None = None
        self._heartbeat_accum = 0
        self._autostart = False
        self._data_dir = ""
        self.backup_handler = None
        try:
            self._domain = Domain(str(self._settings.value("domain", "work")))
        except ValueError:
            self._domain = Domain.WORK
        try:
            self._scope = Period(str(self._settings.value("scope", "day")))
        except ValueError:
            self._scope = Period.DAY
        self._last_day = self.engine.now().date()
        self.view_day: date = self._last_day
        self._scope_buttons: dict[Period, QPushButton] = {}

        self.setObjectName("Root")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.setWindowTitle("WhatFirst")
        # 无边框窗口的缩放是自己实现的（见 nativeEvent）。下限是量出来的：
        # 再窄下去顶部的三个指标标签会被压成一条缝，宁可不给缩到那儿。
        self.setMinimumSize(1000, 580)

        from PyQt5.QtWidgets import QApplication

        screen = QApplication.primaryScreen()
        saved = self._settings.value("geometry")
        if saved is None or not self.restoreGeometry(saved):
            width, height = 1180, 800
            if screen is not None:
                area = screen.availableGeometry()
                width = min(width, area.width() - 60)
                height = min(height, area.height() - 70)
            self.resize(width, height)
            frame = self.frameGeometry()
            frame.moveCenter(screen.availableGeometry().center())
            self.move(frame.topLeft())
        self._clamp_to_screen()
        if self._settings.value("maximized", False, type=bool):
            self.setWindowState(Qt.WindowMaximized)

        # 拖动边缘会连发几十个 resize 事件，攒 400 毫秒再写注册表
        self._geo_timer = QTimer(self)
        self._geo_timer.setSingleShot(True)
        self._geo_timer.setInterval(400)
        self._geo_timer.timeout.connect(self._save_geometry)

        self._build()

        self.overlay = CountdownOverlay()
        self.overlay.pause_clicked.connect(self.toggle_pause)
        self.overlay.stop_clicked.connect(self.finish_current)
        self.overlay.position_changed.connect(self._save_overlay_pos)

        self.toast = ReminderToast()
        self.toast.start_clicked.connect(self.start_task)
        self.toast.snooze_clicked.connect(lambda: self.engine.snooze_reminder(5))
        self.toast.open_requested.connect(lambda _: self.show_and_raise())

        self._wire()
        self.refresh_board()
        self.refresh_stats()
        self.refresh_pool()

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

        self._restore_overlay_pos()
        self._sync_overlay()
        QTimer.singleShot(300, self._maybe_write_report)

    # ---------------- 构建 ----------------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_titlebar())

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self._build_sidebar())

        content = QVBoxLayout()
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(0)
        content.addWidget(self._build_toolbar())

        self.weekstrip = WeekStrip()
        self.weekstrip.day_selected.connect(self._open_day)
        content.addWidget(self.weekstrip)

        self.focusbar = self._build_focusbar()
        content.addWidget(self.focusbar)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_board())
        self.pool_page = PoolPage()
        self.stack.addWidget(self.pool_page)
        self.display_page = DisplayPage()
        self.stack.addWidget(self.display_page)
        self.stats_page = StatsPage()
        self.stack.addWidget(self.stats_page)
        self.settings_page = SettingsPage()
        self.stack.addWidget(self.settings_page)
        content.addWidget(self.stack, 1)

        content.addWidget(self._build_statusbar())

        holder = QWidget()
        holder.setLayout(content)
        body.addWidget(holder, 1)

        shell = QWidget()
        shell.setLayout(body)
        root.addWidget(shell, 1)

    def _build_titlebar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("TitleBar")
        bar.setAttribute(Qt.WA_StyledBackground, True)
        bar.setFixedHeight(42)
        self._titlebar = bar

        layout = QHBoxLayout(bar)
        layout.setContentsMargins(14, 0, 8, 0)
        layout.setSpacing(9)

        mark = QLabel("W")
        mark.setFixedSize(18, 18)
        mark.setAlignment(Qt.AlignCenter)
        mark.setStyleSheet(
            "background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #4d9cf5,stop:1 #7a6cf7);"
            "border-radius:5px;color:#fff;font-size:10px;font-weight:800;"
        )
        layout.addWidget(mark)

        name = QLabel("WhatFirst")
        name.setObjectName("AppName")
        layout.addWidget(name)

        tag = QLabel("先做重要的事")
        tag.setObjectName("AppTag")
        layout.addWidget(tag)

        # 版本号放在标题栏，报问题时报这个，比"最新版"有用
        ver = QLabel(VERSION_LABEL)
        ver.setObjectName("AppVersion")
        ver.setToolTip("版本号。修订记录见 README.md 尾部")
        layout.addWidget(ver)

        layout.addStretch(1)

        for text, tip, handler, obj in [
            ("—", "最小化到托盘（浮窗继续计时）", self.hide_to_tray, "WinBtn"),
            ("▢", "最大化", self._toggle_max, "WinBtn"),
            ("×", "关闭（退到托盘）", self.close_or_hide, "WinBtnClose"),
        ]:
            btn = QPushButton(text)
            btn.setObjectName("WinBtn" if obj == "WinBtn" else "WinBtn")
            if obj == "WinBtnClose":
                btn.setProperty("close", True)
                btn.setStyleSheet(
                    "QPushButton{background:transparent;border:none;border-radius:7px;"
                    f"color:{C.DIM};font-size:13px;min-width:34px;max-width:34px;"
                    "min-height:26px;max-height:26px;}"
                    "QPushButton:hover{background:#e5484d;color:#fff;}"
                )
            btn.setToolTip(tip)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(handler)
            layout.addWidget(btn)

        return bar

    def _build_sidebar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("Sidebar")
        bar.setAttribute(Qt.WA_StyledBackground, True)
        bar.setFixedWidth(60)

        layout = QVBoxLayout(bar)
        layout.setContentsMargins(0, 12, 0, 12)
        layout.setSpacing(6)
        layout.setAlignment(Qt.AlignHCenter)

        self.nav_buttons: list[QPushButton] = []
        for index, (glyph, tip) in enumerate(
            [
                ("▦", "四象限看板"),
                ("◫", "任务池：先接住，再安排"),
                ("▣", "桌面浮窗与右下角提醒"),
                ("▤", "统计（日 / 周 / 月 / 年）"),
                ("⚙", "设置"),
            ]
        ):
            btn = QPushButton(glyph)
            btn.setObjectName("NavBtn")
            btn.setToolTip(tip)
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _, i=index: self.switch_page(i))
            layout.addWidget(btn, 0, Qt.AlignHCenter)
            self.nav_buttons.append(btn)
        self.nav_buttons[PAGE_BOARD].setChecked(True)

        layout.addStretch(1)
        return bar

    def _build_toolbar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("Toolbar")
        bar.setAttribute(Qt.WA_StyledBackground, True)
        bar.setFixedHeight(64)

        layout = QHBoxLayout(bar)
        layout.setContentsMargins(18, 10, 18, 10)
        layout.setSpacing(9)

        # ---- 日期导航 ----
        col = QVBoxLayout()
        col.setSpacing(2)

        nav = QHBoxLayout()
        nav.setSpacing(3)
        self.prev_btn = QPushButton("◀")
        self.prev_btn.setObjectName("DateNav")
        self.prev_btn.setToolTip("前一天")
        self.prev_btn.setCursor(Qt.PointingHandCursor)
        self.prev_btn.clicked.connect(lambda: self.shift_day(-1))
        nav.addWidget(self.prev_btn)

        self.date_btn = QPushButton("")
        self.date_btn.setObjectName("DateTitle")
        self.date_btn.setCursor(Qt.PointingHandCursor)
        self.date_btn.setToolTip("点开日历选日期")
        self.date_btn.clicked.connect(self.pick_day)
        nav.addWidget(self.date_btn)

        self.next_btn = QPushButton("▶")
        self.next_btn.setObjectName("DateNav")
        self.next_btn.setToolTip("后一天")
        self.next_btn.setCursor(Qt.PointingHandCursor)
        self.next_btn.clicked.connect(lambda: self.shift_day(1))
        nav.addWidget(self.next_btn)

        self.today_btn = QPushButton("回到今天")
        self.today_btn.setObjectName("TodayChip")
        self.today_btn.setCursor(Qt.PointingHandCursor)
        self.today_btn.clicked.connect(lambda: self.set_view_day(self.engine.now().date()))
        self.today_btn.setVisible(False)
        nav.addWidget(self.today_btn)
        nav.addStretch(1)
        col.addLayout(nav)

        self.week_label = QLabel("")
        self.week_label.setObjectName("PageSub")

        # 日 / 周 / 月 / 年：日层是执行，周月年是规划层
        scope_row = QHBoxLayout()
        scope_row.setSpacing(2)
        for each in Period:
            btn = QPushButton(each.label)
            btn.setObjectName("ScopeBtn")
            btn.setCheckable(True)
            btn.setChecked(each is self._scope)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(
                {
                    Period.DAY: "当天要做的活，可以计时",
                    Period.WEEK: "这一周的方向性规划，不计时",
                    Period.MONTH: "这个月的重点，不计时",
                    Period.YEAR: "这一年的目标，不计时",
                }[each]
            )
            btn.clicked.connect(lambda _, p=each: self.set_scope(p))
            scope_row.addWidget(btn)
            self._scope_buttons[each] = btn
        scope_row.addWidget(self.week_label, 1)
        col.addLayout(scope_row)
        layout.addLayout(col)

        # ---- 工作 / 生活：两套四象限分开算 ----
        group = QFrame()
        group.setObjectName("SegGroup")
        group.setAttribute(Qt.WA_StyledBackground, True)
        gv = QHBoxLayout(group)
        gv.setContentsMargins(2, 2, 2, 2)
        gv.setSpacing(2)

        self.domain_buttons: dict[Domain, QPushButton] = {}
        for each in Domain:
            btn = QPushButton(each.label)
            btn.setObjectName("SegBtn")
            btn.setProperty("tone", str(each))
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setChecked(each is self._domain)
            btn.setToolTip(f"{each.label}：{each.hint}")
            btn.clicked.connect(lambda _, d=each: self.set_domain(d))
            gv.addWidget(btn)
            self.domain_buttons[each] = btn
        layout.addWidget(group)

        layout.addSpacing(6)

        self.chip_total = QLabel("已投入 0m")
        self.chip_total.setObjectName("Chip")
        self.chip_done = QLabel("完成 0/0")
        self.chip_done.setObjectName("Chip")
        self.chip_q2 = QLabel("Q2 0%")
        self.chip_q2.setObjectName("ChipQ2")
        for chip in (self.chip_total, self.chip_done, self.chip_q2):
            layout.addWidget(chip)

        layout.addStretch(1)

        self.schedule_btn = QPushButton("安排任务")
        self.schedule_btn.setObjectName("Ghost")
        self.schedule_btn.setToolTip("给指定的日期/时刻加任务")
        self.schedule_btn.setCursor(Qt.PointingHandCursor)
        self.schedule_btn.clicked.connect(self.open_task_dialog)
        layout.addWidget(self.schedule_btn)

        self.adhoc_btn = QPushButton("临时任务")
        self.adhoc_btn.setObjectName("Ghost")
        self.adhoc_btn.setCursor(Qt.PointingHandCursor)
        self.adhoc_btn.clicked.connect(self.add_adhoc)
        layout.addWidget(self.adhoc_btn)

        self.start_next_btn = QPushButton("开始下一个")
        self.start_next_btn.setObjectName("Primary")
        self.start_next_btn.setCursor(Qt.PointingHandCursor)
        self.start_next_btn.clicked.connect(self.start_next)
        layout.addWidget(self.start_next_btn)

        return bar

    def _build_focusbar(self) -> QWidget:
        wrapper = QWidget()
        self._focusbar_wrapper = wrapper
        layout = QHBoxLayout(wrapper)
        layout.setContentsMargins(18, 12, 18, 0)

        bar = QFrame()
        bar.setObjectName("FocusBar")
        bar.setAttribute(Qt.WA_StyledBackground, True)
        bar.setProperty("empty", "false")
        bar.setFixedHeight(56)
        self._focusbar_frame = bar

        inner = QHBoxLayout(bar)
        inner.setContentsMargins(14, 8, 10, 8)
        inner.setSpacing(10)

        self.focus_dot = QLabel()
        self.focus_dot.setFixedSize(8, 8)
        self.focus_dot.setStyleSheet(f"background:{C.OK};border-radius:4px;")
        inner.addWidget(self.focus_dot)

        col = QVBoxLayout()
        col.setSpacing(1)
        self.focus_name = QLabel("现在没有正在计时的任务")
        self.focus_name.setObjectName("FocusName")
        col.addWidget(self.focus_name)
        self.focus_meta = QLabel("点任务左边的圆钮开始，或按「开始下一个」")
        self.focus_meta.setObjectName("FocusMeta")
        col.addWidget(self.focus_meta)
        inner.addLayout(col, 1)

        self.focus_time = QLabel("")
        self.focus_time.setObjectName("FocusTime")
        inner.addWidget(self.focus_time)

        self.pause_btn = QPushButton("暂停")
        self.pause_btn.setObjectName("IconBtn")
        self.pause_btn.setToolTip("暂停 / 继续")
        self.pause_btn.clicked.connect(self.toggle_pause)
        self.pause_btn.setVisible(False)
        inner.addWidget(self.pause_btn)

        self.finish_btn = QPushButton("结束")
        self.finish_btn.setObjectName("IconBtn")
        self.finish_btn.setToolTip("结束并记录，标记完成")
        self.finish_btn.clicked.connect(self.finish_current)
        self.finish_btn.setVisible(False)
        inner.addWidget(self.finish_btn)

        layout.addWidget(bar)
        return wrapper

    def _build_board(self) -> QWidget:
        page = QWidget()
        grid = QGridLayout(page)
        grid.setContentsMargins(18, 12, 18, 12)
        grid.setSpacing(12)

        self.cards: dict[Quadrant, QuadrantCard] = {}
        for index, guide in enumerate(self.engine.guides()):
            card = QuadrantCard(guide)
            card.add_requested.connect(self.add_task)
            card.start_requested.connect(self.start_task)
            card.task_action.connect(self._on_task_action)
            card.guide_toggled.connect(self._toggle_guide)
            grid.addWidget(card, index // 2, index % 2)
            self.cards[guide.quadrant] = card

        return page

    def _build_statusbar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("StatusBar")
        bar.setAttribute(Qt.WA_StyledBackground, True)
        bar.setFixedHeight(28)

        layout = QHBoxLayout(bar)
        layout.setContentsMargins(16, 0, 16, 0)
        layout.setSpacing(12)

        self.status_ok = QLabel("引擎就绪 · 数据已落盘")
        self.status_ok.setObjectName("StatusOk")
        layout.addWidget(self.status_ok)

        self.status_hint = QLabel("")
        self.status_hint.setObjectName("StatusText")
        layout.addWidget(self.status_hint)

        layout.addStretch(1)

        for text in ("右键任务可移动象限 / 放弃 / 删除", "关闭窗口退到托盘"):
            label = QLabel(text)
            label.setObjectName("StatusText")
            layout.addWidget(label)

        return bar

    # ---------------- 连接 ----------------
    def _wire(self) -> None:
        self.engine.subscribe(self._on_engine_event)
        self.settings_page.settings_changed.connect(self._apply_settings)
        self.settings_page.open_report.connect(self.open_report)
        self.settings_page.open_data_dir.connect(self._open_data_dir)
        self.settings_page.backup_now.connect(self._backup_now)

        self.display_page.preview_overlay.connect(self.preview_overlay)
        self.display_page.preview_toast.connect(self.fire_demo_reminder)
        self.display_page.reminder_changed.connect(self._apply_reminder_settings)
        self.display_page.reset_overlay_pos.connect(self._reset_overlay_pos)

        self.stats_page.period_changed.connect(lambda *_: self.refresh_stats())
        self.stats_page.timelog_requested.connect(lambda: self.open_timelog())

        self.pool_page.new_requested.connect(self.pool_new)
        self.pool_page.item_action.connect(self._on_pool_action)
        self.pool_page.filter_changed.connect(self.refresh_pool)

        # 领域是全局上下文：看板、统计、提醒都认它
        self.engine.set_active_domain(self._domain)

        # 自启动以注册表为准：用户手工清过、或 exe 换了位置，勾选框都会如实反映
        self._autostart = autostart.is_enabled()
        values = {
            "close_to_tray": self._settings.value("tray", True, type=bool),
            "auto_report": self._settings.value("report", True, type=bool),
            "autostart": self._autostart,
        }
        self.settings_page.load(values)
        self._apply_settings(values)

        interval = int(self._settings.value("interval", 15))
        display = int(self._settings.value("display", 30))
        remind = self._settings.value("remind", True, type=bool)
        self.display_page.load_reminder(interval, display, remind)
        self._apply_reminder_settings(interval, display, remind)

        # 上次退出时停在周/月/年，就接着停在那儿
        self._apply_scope_chrome()

    def _apply_settings(self, values: dict) -> None:
        self._close_to_tray = bool(values["close_to_tray"])
        self._auto_report = bool(values["auto_report"])
        self._settings.setValue("tray", values["close_to_tray"])
        self._settings.setValue("report", values["auto_report"])

        want = bool(values.get("autostart", False))
        if want != self._autostart:
            if autostart.set_enabled(want):
                self._autostart = want
            else:
                # 注册表写不进去就把勾选退回原样，别让界面撒谎
                self.settings_page.set_autostart(self._autostart)
                self.status_ok.setText("开机自启动没写进注册表，已保持原状态")
        self._update_status()

    def _apply_reminder_settings(self, interval: int, display: int, enabled: bool = True) -> None:
        self.engine.set_reminder_interval(int(interval))
        self.engine.set_reminder_display(int(display))
        self.engine.set_reminders_enabled(bool(enabled))
        self._settings.setValue("interval", int(interval))
        self._settings.setValue("display", int(display))
        self._settings.setValue("remind", bool(enabled))
        self._update_status()
        if self.stack.currentIndex() == PAGE_DISPLAY:
            self._sync_display_page()

    def _open_data_dir(self) -> None:
        """在资源管理器里打开数据目录（data/ 就在 exe 旁边）。"""
        import os

        path = self._data_dir
        if not path:
            return
        try:
            os.startfile(path)   # noqa: S606 - Windows 上这就是"打开文件夹"
        except Exception:  # noqa: BLE001
            self.status_ok.setText(f"打不开目录：{path}")

    def _backup_now(self) -> None:
        """备份交给 bootstrap 装配进来的回调，界面层不碰数据库。"""
        if self.backup_handler is None:
            self.status_ok.setText("备份功能未装配")
            return
        try:
            message = self.backup_handler()
        except Exception as error:  # noqa: BLE001 - 备份失败不该把程序带崩
            self.status_ok.setText(f"备份失败：{error}")
            return
        self.status_ok.setText(message)

    def set_paths(self, data_dir: str, report_name: str) -> None:
        self._data_dir = data_dir
        self.settings_page.set_paths(data_dir, report_name)

    # ---------------- 引擎事件 ----------------
    def _on_engine_event(self, topic: str, payload) -> None:
        QTimer.singleShot(0, self._refresh_after_change)

    def _refresh_after_change(self) -> None:
        self.refresh_board()
        # 年视图要翻 365 天账，别在每次改任务时都重算一遍
        if self.stack.currentIndex() == PAGE_STATS or self.stats_page.period is Period.DAY:
            self.refresh_stats()
        self.refresh_pool()
        self._sync_overlay()

    # ---------------- 领域 ----------------
    def set_domain(self, domain: Domain) -> None:
        """切工作 / 生活。看板、日期条、统计、提醒的"下一个"一起换。"""
        if domain is self._domain:
            return
        self._domain = domain
        self._settings.setValue("domain", str(domain))
        self.engine.set_active_domain(domain)
        for each, btn in self.domain_buttons.items():
            btn.setChecked(each is domain)
        self.refresh_board()
        self.refresh_stats()
        self.refresh_pool()

    # ---------------- 刷新 ----------------
    def refresh_board(self, day=None) -> None:
        if day is not None:
            self.view_day = day
        if self._scope is Period.DAY:
            self._refresh_day_board()
        else:
            self._refresh_plan_board()
        self._update_status()
        self._update_clock()

    def _refresh_day_board(self) -> None:
        target = self.view_day
        now = self.engine.now()
        is_today = target == now.date()

        state = self.engine.timer_state()
        current_id = state.task_id if state else None
        buckets = self.engine.tasks_by_quadrant(target, self._domain, Period.DAY)

        for quadrant, card in self.cards.items():
            rows = []
            total = 0
            for task in buckets[quadrant]:
                actual = self.engine.task_actual_seconds(task.id)
                due = task.due_minutes(now) if is_today else None
                if due is not None:
                    due = max(1, due)   # 刚踩点也算"已到点"，别让 0 变假值
                rows.append((task, actual, task.id == current_id, due))
                if task.status.is_open or task.status is TaskStatus.DONE:
                    total += task.estimated_minutes or 0
            card.set_plan_mode(False)
            card.set_tasks(rows, total, timing=True)

        stats = self.engine.daily_stats(target, self._domain)
        self._set_chip_tone(plan=False)
        self.chip_total.setText(f"已投入 {fmt_minutes(stats.total_seconds)}")
        self.chip_done.setText(f"完成 {stats.task_done}/{stats.task_total}")
        q2 = next((r for r in stats.quadrants if r.quadrant is Quadrant.Q2), None)
        if q2 is not None:
            self.chip_q2.setText(f"Q2 {q2.ratio:.0f}%")

        self._update_date_header(stats)
        self._update_weekstrip()
        self._update_focusbar(state)

    def _refresh_plan_board(self) -> None:
        """周 / 月 / 年视图：只摆规划，不摆钟。"""
        span = self.engine.period_range(self._scope, self.view_day)
        buckets = self.engine.tasks_by_quadrant(span.start, self._domain, self._scope)
        summary = self.engine.plan_summary(self._scope, self.view_day, self._domain)

        for quadrant, card in self.cards.items():
            rows = [(t, 0, False, None) for t in buckets[quadrant]]
            done = sum(1 for t in rows if t[0].status is TaskStatus.DONE)
            exec_row = summary["execution"][quadrant]
            pieces = [f"{len(rows)} 项规划"]
            if done:
                pieces.append(f"完成 {done}")
            if exec_row["total"]:
                # 这一层的规划，下面已经排了几条日任务
                pieces.append(f"已排 {exec_row['total']}")
            card.set_plan_mode(True)
            card.set_tasks(rows, 0, timing=False, summary=" · ".join(pieces))

        self._set_chip_tone(plan=True)
        self.chip_total.setText(f"规划 {summary['total']} 项")
        self.chip_done.setText(f"完成 {summary['done']}/{summary['total']}")
        self.chip_q2.setText(f"已排 {summary['execution_total']} 条日任务")

        self._update_date_header(None)
        self._update_weekstrip()
        self._update_focusbar(None)

    def _set_chip_tone(self, plan: bool) -> None:
        """Q2 占比 chip 在规划视图里装的是别的东西，换掉强调色免得误导。

        直接写行内样式而不是靠 QSS 属性选择器 —— 后者在 polish 时机上不稳，
        实测切换后颜色不跟着变。
        """
        if getattr(self, "_chip_plan", None) is plan:
            return
        self._chip_plan = plan
        if plan:
            self.chip_q2.setStyleSheet(
                f"background:{C.SURFACE3};border:1px solid {C.BORDER_SOFT};"
                f"border-radius:10px;padding:2px 9px;color:{C.DIM};font-size:11px;"
            )
        else:
            self.chip_q2.setStyleSheet("")

    def _period_title(self, span: PeriodRange) -> str:
        if self._scope is Period.WEEK:
            iso = span.start.isocalendar()
            head = f"第 {iso.week} 周 · " if span.start.year == span.end.year else f"{iso.year} 年第 {iso.week} 周 · "
            tail = f"{span.start.month}/{span.start.day} – {span.end.month}/{span.end.day}"
            return head + tail
        if self._scope is Period.MONTH:
            return f"{span.start.year} 年 {span.start.month} 月"
        return f"{span.start.year} 年"

    def _update_date_header(self, stats) -> None:
        today = self.engine.now().date()
        if self._scope is not Period.DAY:
            span = self.engine.period_range(self._scope, self.view_day)
            self.date_btn.setText(f"{self._period_title(span)}  ▾")
            self.today_btn.setVisible(not span.contains(today))
            if self._scope is Period.WEEK:
                self.week_label.setText(
                    f"{span.start.year} 年 · 规划不计时，右键可排到某天"
                )
            elif self._scope is Period.MONTH:
                self.week_label.setText(f"{span.days} 天 · 规划不计时，右键可排到某天")
            else:
                self.week_label.setText(f"{span.days} 天 · 年度规划，右键可排到某天")
            return

        target = self.view_day
        is_today = target == today
        self.date_btn.setText(
            f"{target.month} 月 {target.day} 日 · 周{WEEKDAY[target.weekday()]}  ▾"
        )
        self.today_btn.setVisible(not is_today)

        if is_today:
            text = f"第 {target.isocalendar().week} 周 · 今天"
        else:
            delta = (target - today).days
            when = f"{delta} 天后" if delta > 0 else f"{-delta} 天前"
            text = f"第 {target.isocalendar().week} 周 · {when} · 当天 {stats.task_total} 项"

        # 日层干活时也能看见这周的规划，不然规划层像被藏起来了
        week_plans = self.engine.list_tasks(target, self._domain, Period.WEEK)
        if week_plans:
            done = sum(1 for t in week_plans if t.status is TaskStatus.DONE)
            text += f" · 本周规划 {len(week_plans)} 项" + (f"（完成 {done}）" if done else "")
        self.week_label.setText(text)

    def _update_weekstrip(self) -> None:
        today = self.engine.now().date()
        if self._scope in (Period.MONTH, Period.YEAR):
            # 月/年视图一屏放不下 7 格日卡片，收起来，别挤掉象限
            self.weekstrip.setVisible(False)
            return
        self.weekstrip.setVisible(True)

        if self._scope is Period.WEEK:
            span = self.engine.period_range(Period.WEEK, self.view_day)
            self.weekstrip.set_days(
                self.engine.week_overview(span.start, 7, self._domain), today, None
            )
            return

        start = today
        # 逛到今天这七天之外时，日期条跟着走，否则今天永远是第一格会很怪
        if self.view_day < today or (self.view_day - today).days > 6:
            start = self.view_day
        self.weekstrip.set_days(
            self.engine.week_overview(start, 7, self._domain), today, self.view_day
        )

    def refresh_stats(self, day=None) -> None:
        if day is not None:
            self.stats_page.set_anchor(day)
        period, anchor = self.stats_page.period, self.stats_page.anchor
        stats = self.engine.period_stats(period, anchor, self._domain)
        breakdown = self.engine.period_breakdown(period, anchor, self._domain)
        self.stats_page.render(stats, breakdown, self.engine.now().date(), self._domain)
        self._sync_display_page()

    def refresh_pool(self) -> None:
        items = self.engine.pool_list(
            self.pool_page.status_filter, self._domain, self.pool_page.keyword
        )
        counts = self.engine.pool_counts(self._domain)
        self.pool_page.set_items(items, counts, self.engine.now().date())
        waiting = counts.get("waiting", 0)
        self.nav_buttons[PAGE_POOL].setToolTip(
            f"任务池：{waiting} 条待安排" if waiting else "任务池：先接住，再安排"
        )

    # ---------------- 周期导航 ----------------
    def set_view_day(self, day) -> None:
        """跳到某一天。周/月/年视图下等于跳到包含这一天的那一周/月/年。"""
        if day == self.view_day:
            return
        self.view_day = day
        self.refresh_board()
        self.refresh_stats(day)

    def _open_day(self, day) -> None:
        """日期条上点某天：切回日视图并落到那天。"""
        self.view_day = day
        if self._scope is not Period.DAY:
            self._set_scope(Period.DAY, refresh=False)
        self.refresh_board()
        self.refresh_stats(day)

    def shift_day(self, offset: int) -> None:
        """按当前层级翻页：日翻天，周翻周，月翻月，年翻年。"""
        self.view_day = shift_anchor(self._scope, self.view_day, offset)
        self.refresh_board()
        self.refresh_stats()

    def set_scope(self, scope: Period) -> None:
        scope = Period.parse(scope)
        if scope is self._scope:
            return
        self._set_scope(scope)

    def _set_scope(self, scope: Period, refresh: bool = True) -> None:
        self._scope = scope
        self._settings.setValue("scope", str(scope))
        for each, btn in self._scope_buttons.items():
            btn.setChecked(each is scope)
        self._apply_scope_chrome()
        if refresh:
            self.refresh_board()
            self.refresh_stats()

    def _apply_scope_chrome(self) -> None:
        """日层才有的东西（计时条、临时任务、开始下一个），规划层收起来。"""
        day = self._scope is Period.DAY
        self._focusbar_wrapper.setVisible(day)
        self.adhoc_btn.setVisible(day)
        self.start_next_btn.setVisible(day)
        self.schedule_btn.setText("安排任务" if day else f"添加{self._scope.label}规划")
        self.schedule_btn.setToolTip(
            "给指定的日期/时刻加任务" if day else "给这个周期加一条规划（不计时）"
        )
        unit = {
            Period.DAY: "天",
            Period.WEEK: "周",
            Period.MONTH: "月",
            Period.YEAR: "年",
        }[self._scope]
        self.prev_btn.setToolTip(f"前一{unit}")
        self.next_btn.setToolTip(f"后一{unit}")

    def pick_day(self) -> None:
        today = self.engine.now().date()
        counts = self.engine.task_counts(
            today - timedelta(days=30), today + timedelta(days=90), self._domain
        )
        dialog = DayPickerDialog(self.view_day, counts, self)
        if dialog.exec_() == QDialog.Accepted:
            self.set_view_day(dialog.selected())

    def _update_focusbar(self, state: TimerState | None) -> None:
        if state is None:
            self._focusbar_frame.setProperty("empty", "true")
            self._focusbar_frame.style().unpolish(self._focusbar_frame)
            self._focusbar_frame.style().polish(self._focusbar_frame)
            self.focus_name.setText("现在没有正在计时的任务")
            self.focus_meta.setText("点任务左边的圆钮开始，或按「开始下一个」")
            self.focus_time.setText("")
            self.pause_btn.setVisible(False)
            self.finish_btn.setVisible(False)
            self.focus_dot.setStyleSheet(f"background:{C.MUTE};border-radius:4px;")
            return

        self._focusbar_frame.setProperty("empty", "false")
        self._focusbar_frame.style().unpolish(self._focusbar_frame)
        self._focusbar_frame.style().polish(self._focusbar_frame)

        self.focus_name.setText(state.title)
        plan = f"预计 {state.planned_minutes} 分钟" if state.planned_minutes else "未设预估"
        meta = f"{state.quadrant.full_label} · {plan} · 桌面浮窗已开启"
        if state.domain is not self._domain:
            meta = f"正在计时的是「{state.domain.label}」的任务 · " + meta
        elif self.view_day != self.engine.now().date():
            meta = "正在计时的是「今天」的任务 · " + meta
        self.focus_meta.setText(meta)
        self.pause_btn.setVisible(True)
        self.finish_btn.setVisible(True)
        self.pause_btn.setText("继续" if state.is_paused else "暂停")
        self.focus_dot.setStyleSheet(
            f"background:{C.MUTE if state.is_paused else C.OK};border-radius:4px;"
        )

    def _update_status(self) -> None:
        due = self.engine.next_reminder_at()
        pieces = [self._domain.label]
        if self._scope is not Period.DAY:
            state = self.engine.timer_state()
            if state is not None:
                # 规划视图把计时条藏起来了，但钟还在跑，得让人知道
                pieces.append(f"正在计时：{state.title}")
            pieces.append(f"{self._scope.label}规划 · 不计时")
        if due:
            pieces.append(f"下次提醒 {due.strftime('%H:%M')}")
        if self.engine.reminders_enabled:
            pieces.append(f"提醒间隔 {self.engine.reminder_interval} 分钟")
        else:
            pieces.append("定时提醒已关")
        waiting = self.engine.pool_counts(self._domain).get("waiting", 0)
        if waiting:
            pieces.append(f"任务池 {waiting} 条待安排")
        if self._autostart:
            pieces.append("开机自启")
        self.status_hint.setText("    ".join(pieces))

    # ---------------- 计时动作 ----------------
    def start_task(self, task_id: str) -> None:
        self.engine.start(task_id)
        self.refresh_board()
        self._sync_overlay()
        self.overlay.show()
        self.overlay.raise_()

    def toggle_pause(self) -> None:
        state = self.engine.timer_state()
        if state is None:
            return
        if state.is_paused:
            self.engine.resume()
        else:
            self.engine.pause()
        self.refresh_board()
        self._sync_overlay()

    def finish_current(self) -> None:
        if self.engine.timer_state() is None:
            return
        self.engine.stop(completed=True)
        self.overlay.hide()
        self.refresh_board()
        self._maybe_write_report()

    def start_next(self) -> None:
        task = self.engine.next_task(day=self.view_day, domain=self._domain)
        if task is None:
            self.status_hint.setText(f"这天没有待办了（{self._domain.label}）")
            return
        self.start_task(task.id)

    # ---------------- 任务动作 ----------------
    def add_task(self, quadrant: int, title: str, minutes: int) -> None:
        self.engine.add_task(
            title,
            Quadrant(quadrant),
            minutes or None,
            day=self.view_day,
            domain=self._domain,
            scope=self._scope,
        )
        self.refresh_board()

    def open_task_dialog(self) -> None:
        """给指定日期（和时刻）安排任务；规划层则是加一条周/月/年规划。"""
        dialog = TaskDialog(
            self, day=self.view_day, domain=self._domain, scope=self._scope
        )
        if dialog.exec_() != QDialog.Accepted:
            return
        values = dialog.values()
        if not values["title"]:
            return
        task = self.engine.add_task(
            values["title"],
            values["quadrant"],
            values["minutes"] or None,
            day=values["day"],
            start_time=values["start_time"],
            domain=values["domain"],
            scope=values["scope"],
        )
        self._follow_task(task)

    def _follow_task(self, task: Task) -> None:
        """新任务落在别的领域/别的日子/别的层级时，把界面跟过去，否则用户以为没保存。"""
        if task.domain is not self._domain:
            self.set_domain(task.domain)
        if task.scope is not self._scope:
            self._set_scope(task.scope, refresh=False)
        self.view_day = task.day
        self.refresh_board()
        self.refresh_stats(task.day)

    def edit_schedule(self, task_id: str) -> None:
        task = next(
            (t for t in self.engine.list_tasks(self.view_day, None, self._scope) if t.id == task_id),
            None,
        )
        if task is None:
            return
        dialog = TaskDialog(self, task=task, domain=self._domain)
        if dialog.exec_() != QDialog.Accepted:
            return
        values = dialog.values()
        if not values["title"]:
            return
        updated = self.engine.update_task(
            task_id,
            title=values["title"],
            quadrant=values["quadrant"],
            estimated_minutes=values["minutes"] or None,
            day=values["day"],
            start_time=values["start_time"],
            domain=values["domain"],
            scope=values["scope"],
        )
        self._follow_task(updated)

    def plan_to_day(self, task_id: str) -> None:
        """周/月/年规划 → 具体某天的日任务。原规划保留，这条才是能计时的。"""
        plan = next(
            (t for t in self.engine.list_tasks(self.view_day, None, self._scope) if t.id == task_id),
            None,
        )
        if plan is None:
            return

        # 默认给今天（今天在本周期内），否则给周期第一天，省一次翻日历
        span = self.engine.period_range(self._scope, self.view_day)
        today = self.engine.now().date()
        default_day = today if span.contains(today) else span.start

        dialog = TaskDialog(
            self, day=default_day, quadrant=plan.quadrant, domain=plan.domain, scope=Period.DAY
        )
        dialog.setWindowTitle("把规划排到某天")
        dialog.title.setText(plan.title)
        dialog.title.setToolTip("原规划会保留；这里生成的是一条可以计时的当天任务")
        if dialog.exec_() != QDialog.Accepted:
            return
        values = dialog.values()
        if not values["title"]:
            return
        task = self.engine.plan_to_day(
            task_id,
            values["day"],
            values["minutes"] or None,
            values["start_time"],
            values["title"],
        )
        self._follow_task(task)
        self.status_ok.setText(f"规划已排到 {task.day.isoformat()}：{task.title}")

    def add_adhoc(self) -> None:
        dialog = AdhocDialog(self)
        if dialog.exec_() == QDialog.Accepted:
            title, quadrant, minutes = dialog.values()
            if title:
                self.engine.add_task(
                    title,
                    quadrant,
                    minutes or None,
                    adhoc=True,
                    day=self.view_day,
                    domain=self._domain,
                )
                self.refresh_board()

    # ---------------- 补录 / 校正工时 ----------------
    def open_timelog(self, task: Task | None = None) -> None:
        """忘记开计时、或这活压根没入册，都从这里把时间补回来。"""
        day = self.view_day if self._scope is Period.DAY else self.engine.now().date()
        dialog = TimeLogDialog(self.engine, self, task=task, day=day, domain=self._domain)
        dialog.exec_()
        self.refresh_board()
        self.refresh_stats()
        self._maybe_write_report(day)
        if day != self.engine.now().date():
            # 补的是过去某天，当天那页也顺手刷一遍
            self._maybe_write_report()

    # ---------------- 任务池 ----------------
    def pool_new(self) -> None:
        dialog = PoolDialog(self, domain=self._domain)
        if dialog.exec_() != QDialog.Accepted:
            return
        values = dialog.values()
        if not values["title"]:
            return
        item = self.engine.pool_add(**values)
        if item.domain is not self._domain:
            self.set_domain(item.domain)
        self.switch_page(PAGE_POOL)
        self.refresh_pool()
        self.status_ok.setText(f"已记进任务池：{item.title}")

    def pool_edit(self, item_id: str) -> None:
        item = self.engine.pool_get(item_id)
        if item is None:
            return
        dialog = PoolDialog(self, item=item, domain=self._domain)
        if dialog.exec_() != QDialog.Accepted:
            return
        values = dialog.values()
        if not values["title"]:
            return
        updated = self.engine.pool_update(item_id, **values)
        if updated.domain is not self._domain:
            self.set_domain(updated.domain)
        self.refresh_pool()

    def pool_plan(self, item_id: str) -> None:
        """池条目 → 当天的四象限任务。这才是"安排"的那一下。"""
        item = self.engine.pool_get(item_id)
        if item is None:
            return
        dialog = TaskDialog(self, day=self.view_day, domain=item.domain)
        dialog.setWindowTitle("从任务池安排")
        # 预填池子里的信息：象限留空让用户判断，标题和耗时先给个起点
        dialog.title.setText(item.title)
        if item.content:
            dialog.title.setToolTip(item.content)
        if dialog.exec_() != QDialog.Accepted:
            return
        values = dialog.values()
        if not values["title"]:
            return
        task = self.engine.pool_plan(
            item_id,
            values["quadrant"],
            day=values["day"],
            minutes=values["minutes"] or None,
            start_time=values["start_time"],
            title=values["title"],
        )
        self._follow_task(task)
        self.switch_page(PAGE_BOARD)
        self.refresh_pool()
        self.status_ok.setText(f"已排进 {task.day.isoformat()}：{task.title}")

    def _on_pool_action(self, action: str, item_id: str) -> None:
        if action == "edit":
            self.pool_edit(item_id)
            return
        if action == "plan":
            self.pool_plan(item_id)
            return
        if action == "archive":
            self.engine.pool_archive(item_id)
        elif action == "reopen":
            self.engine.pool_reopen(item_id)
        elif action == "delete":
            self.engine.pool_delete(item_id)
        self.refresh_pool()

    def _on_task_action(self, action: str, task_id: str) -> None:
        if action == "done":
            self.engine.complete_task(task_id)
        elif action == "reopen":
            self.engine.reopen_task(task_id)
        elif action == "drop":
            self.engine.drop_task(task_id)
        elif action == "delete":
            self.engine.delete_task(task_id)
        elif action == "plan:day":
            self.plan_to_day(task_id)
            return
        elif action == "schedule":
            self.edit_schedule(task_id)
            return
        elif action == "carry":
            self.engine.carry_over(task_id)
            self.refresh_board()
            self.refresh_stats()
            return
        elif action == "timelog":
            self.open_timelog(self.engine.get_task(task_id))
            return
        elif action.startswith("move:"):
            self.engine.move_task(task_id, Quadrant(int(action.split(":")[1])))
        self.refresh_board()
        self._sync_overlay()

    def _toggle_guide(self, quadrant: int) -> None:
        target = Quadrant(quadrant)
        if self._active_guide is not None and self._active_guide != target:
            self.cards[Quadrant(self._active_guide)].toggle_guide(False)
        card = self.cards[target]
        show = not card.guide_visible
        card.toggle_guide(show)
        self._active_guide = quadrant if show else None

    # ---------------- 页面 ----------------
    def switch_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for i, btn in enumerate(self.nav_buttons):
            btn.setChecked(i == index)
        if index == PAGE_STATS:
            self.refresh_stats()
        elif index == PAGE_DISPLAY:
            self._sync_display_page()
        elif index == PAGE_POOL:
            self.refresh_pool()

    # ---------------- 定时 ----------------
    def _tick(self) -> None:
        now = datetime.now()

        if now.date() != self._last_day:
            previous = self._last_day
            self._last_day = now.date()
            if self.view_day == previous:
                self.view_day = now.date()   # 正看着"今天"就跟着跨天
            self._maybe_write_report()
            self.refresh_board()
            self.refresh_stats()
            self.refresh_pool()

        self._heartbeat_accum += 1
        if self._heartbeat_accum >= 30:
            self._heartbeat_accum = 0
            self.engine.heartbeat()
            if self._auto_report:
                self._maybe_write_report()

        self._update_clock()
        self._poll_reminder()
        if self.stack.currentIndex() == PAGE_DISPLAY:
            self._sync_display_page()

    def _update_clock(self) -> None:
        state = self.engine.timer_state()
        if state is None:
            return

        drift = 0.0 if state.is_paused else (datetime.now() - state.as_of).total_seconds()
        elapsed = int(state.elapsed_seconds + max(0.0, drift))

        if state.planned_minutes:
            remaining = state.planned_minutes * 60 - elapsed
            self.focus_time.setText(fmt_clock(remaining))
            self.focus_time.setStyleSheet(f"color:{C.Q1 if remaining < 0 else C.TEXT};")
        else:
            self.focus_time.setText(fmt_clock(elapsed))
            self.focus_time.setStyleSheet(f"color:{C.TEXT};")

        self.overlay.update_state(state, remaining if state.planned_minutes else elapsed)

    def _poll_reminder(self) -> None:
        reminder = self.engine.poll_reminder()
        if reminder is None:
            return
        self.toast.show_reminder(reminder, self.engine.reminder_display)
        self._update_status()

    # ---------------- 浮窗 ----------------
    def _sync_overlay(self) -> None:
        state = self.engine.timer_state()
        if state is None:
            self.overlay.hide()
            return
        remaining = (
            state.planned_minutes * 60 - state.elapsed_seconds
            if state.planned_minutes
            else state.elapsed_seconds
        )
        self.overlay.update_state(state, remaining)
        self.overlay.show()

    def _restore_overlay_pos(self) -> None:
        pos = self._settings.value("overlay_pos")
        if pos is None:
            screen = self.screen().availableGeometry()
            self.overlay.move(screen.right() - self.overlay.width() - 40, screen.top() + 80)
        else:
            self.overlay.move(pos)

    def _save_overlay_pos(self, pos: QPoint) -> None:
        self._settings.setValue("overlay_pos", pos)

    def _reset_overlay_pos(self) -> None:
        self._settings.remove("overlay_pos")
        self._restore_overlay_pos()

    # ---------------- 桌面与提醒页 ----------------
    def _sample_state(self) -> TimerState:
        """预览用。有真实计时就用真实的，没有就造一个仍在走的样例。"""
        state = self.engine.timer_state()
        if state is not None:
            return state

        now = self.engine.now()
        elapsed = 26 * 60 + now.second
        return TimerState(
            task_id="preview",
            title="示例：投标文件终稿校对",
            quadrant=Quadrant.Q2,
            started_at=now - timedelta(seconds=elapsed),
            as_of=now,
            elapsed_seconds=elapsed,
            planned_minutes=90,
        )

    def _sample_reminder(self) -> Reminder:
        now = self.engine.now()
        state = self.engine.timer_state()
        if state is not None:
            return Reminder(
                kind="current",
                title=state.title,
                quadrant=state.quadrant,
                fired_at=now,
                task_id=state.task_id,
                remaining_seconds=state.remaining_seconds,
                planned_minutes=state.planned_minutes,
                elapsed_seconds=state.elapsed_seconds,
            )

        task = self.engine.next_task(day=self.view_day, domain=self._domain)
        if task is not None:
            return Reminder(
                kind="next",
                title=task.title,
                quadrant=task.quadrant,
                fired_at=now,
                task_id=task.id,
                remaining_seconds=task.estimated_seconds,
                planned_minutes=task.estimated_minutes,
            )

        return Reminder(
            kind="next",
            title="示例：把本周复盘写完",
            quadrant=Quadrant.Q2,
            fired_at=now,
            remaining_seconds=3600,
            planned_minutes=60,
        )

    def _sync_display_page(self) -> None:
        tracking = self.engine.timer_state() is not None
        note = (
            "真实数据 · 这是正在计时的任务"
            if tracking
            else "当前没有计时任务，下面是示例数据（拖动它试一下）"
        )
        due = self.engine.next_reminder_at()
        if not self.engine.reminders_enabled:
            next_text = "定时提醒已关闭，只剩「立即弹一次」"
        elif due:
            gap = int((due - self.engine.now()).total_seconds() // 60)
            left = f"，还有 {max(0, gap)} 分钟" if gap >= 0 else ""
            next_text = f"下次提醒 {due.strftime('%H:%M')}{left} · 每 {self.engine.reminder_interval} 分钟"
        else:
            next_text = f"每 {self.engine.reminder_interval} 分钟"
        self.display_page.set_samples(
            self._sample_state(), self._sample_reminder(), note, next_text
        )

    def preview_overlay(self) -> None:
        """在桌面上真的弹一次浮窗，8 秒后回到真实状态。"""
        sample = self._sample_state()
        remaining = (
            sample.planned_minutes * 60 - sample.elapsed_seconds
            if sample.planned_minutes
            else sample.elapsed_seconds
        )
        self.overlay.update_state(sample, remaining)
        self.overlay.show()
        self.overlay.raise_()
        QTimer.singleShot(8000, self._sync_overlay)

    def fire_demo_reminder(self) -> None:
        self.toast.show_reminder(self._sample_reminder(), self.engine.reminder_display)

    # ---------------- 月报 ----------------
    def write_report_now(self) -> None:
        self._maybe_write_report()

    def _maybe_write_report(self, day: date | None = None) -> None:
        try:
            path = self.engine.update_report(day)
            if path is not None:
                self.status_ok.setText(f"台账已更新 · {path.name}")
        except Exception as error:  # noqa: BLE001
            self.status_ok.setText(f"台账写入失败：{error}")

    def open_report(self) -> None:
        path = self.engine.update_report()
        if path is None:
            return
        import os

        os.startfile(str(path))  # noqa: S606

    # ---------------- 窗口行为 ----------------
    def hide_to_tray(self) -> None:
        self.showMinimized()
        if self._close_to_tray:
            self.hide()
            self.hidden_to_tray.emit()

    def close_or_hide(self) -> None:
        self._save_geometry()
        if getattr(self, "_close_to_tray", True):
            self.hide()
            self.hidden_to_tray.emit()
        else:
            self.really_quit()

    def really_quit(self) -> None:
        self._save_geometry()
        self._maybe_write_report()
        self.overlay.hide()
        self.toast.dismiss()
        QTimer.singleShot(0, self._quit_app)

    def _quit_app(self) -> None:
        from PyQt5.QtWidgets import QApplication

        QApplication.instance().quit()

    def show_and_raise(self) -> None:
        self.showNormal()
        # 去掉最小化位并标记为活动窗口，再用 Win32 兜一层：
        # 单靠 raise_()/activateWindow() 在 Windows 上常被前台锁拦掉，
        # 表现就是"点了 exe 却没反应"。
        self.setWindowState((self.windowState() & ~Qt.WindowMinimized) | Qt.WindowActive)
        self.raise_()
        self.activateWindow()
        self._force_foreground()

    def _force_foreground(self) -> None:
        import sys

        if sys.platform != "win32":
            return
        try:
            import ctypes

            user32 = ctypes.windll.user32
            handle = int(self.winId())
            user32.AllowSetForegroundWindow(-1)   # ASFW_ANY
            user32.ShowWindow(handle, 9)          # SW_RESTORE
            user32.SetForegroundWindow(handle)
        except Exception:  # noqa: BLE001 - 拿不到前台就退化成普通 raise
            pass

    def _toggle_max(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def closeEvent(self, event) -> None:  # noqa: N802
        if getattr(self, "_close_to_tray", True):
            event.ignore()
            self.close_or_hide()
        else:
            self.really_quit()
            event.accept()

    # 无边框窗口的拖动 + 缩放
    # 拖动：只在标题栏区域（y <= 42）生效
    # 缩放：走 Win32 WM_NCHITTEST，让系统自己去处理边缘命中，
    #       这样鼠标形状、双击最大化、贴边分屏都是原生的，手感才对。
    RESIZE_MARGIN = 7

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and event.pos().y() <= 42:
            if self.isMaximized():
                event.accept()
                return
            self._drag_offset = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPos() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_offset = None

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        """双击标题栏最大化 / 还原，和系统窗口一致。"""
        if event.button() == Qt.LeftButton and event.pos().y() <= 42:
            self._toggle_max()
            event.accept()

    def nativeEvent(self, event_type, message):  # noqa: N802
        """无边框窗口的四边/四角缩放。

        WM_NCHITTEST 的 lParam 给的是**物理像素**，Qt 的 frameGeometry() 是**逻辑像素**；
        屏幕缩放不是 100% 时两者对不上，热区会整体偏移，所以先按 devicePixelRatio 换算。
        """
        if sys.platform == "win32" and event_type in (
            b"windows_generic_MSG",
            b"windows_dispatcher_MSG",
        ):
            try:
                from ctypes import wintypes

                native = wintypes.MSG.from_address(int(message))
                if native.message == 0x0084:   # WM_NCHITTEST
                    if not (self.isMaximized() or self.isFullScreen()):
                        code = self._resize_code(self._logical_point(native.lParam))
                        if code:
                            return True, code
            except Exception:  # noqa: BLE001 - 命中测试失败就交给 Qt 默认处理
                pass
        return super().nativeEvent(event_type, message)

    def _logical_point(self, lparam: int) -> QPoint:
        """把 WM_NCHITTEST 的物理坐标换成 Qt 的逻辑坐标。"""
        import ctypes

        x = ctypes.c_short(lparam & 0xFFFF).value
        y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
        ratio = self.devicePixelRatioF() or 1.0
        if ratio != 1.0:
            x, y = int(round(x / ratio)), int(round(y / ratio))
        return QPoint(x, y)

    def _resize_code(self, global_pos: QPoint) -> int:
        """返回 HTLEFT 之类的命中码；0 表示不在边框上。"""
        geo = self.frameGeometry()
        margin = self.RESIZE_MARGIN
        # 点离窗口太远说明坐标系对不上（多显示器混合缩放），当作没命中，别乱给热区
        if not geo.adjusted(-margin, -margin, margin, margin).contains(global_pos):
            return 0
        near_left = global_pos.x() - geo.left() <= margin
        near_right = geo.right() - global_pos.x() <= margin
        near_top = global_pos.y() - geo.top() <= margin
        near_bottom = geo.bottom() - global_pos.y() <= margin
        if not (near_left or near_right or near_top or near_bottom):
            return 0
        if near_top and near_left:
            return 13   # HTTOPLEFT
        if near_top and near_right:
            return 14   # HTTOPRIGHT
        if near_bottom and near_left:
            return 16   # HTBOTTOMLEFT
        if near_bottom and near_right:
            return 17   # HTBOTTOMRIGHT
        if near_left:
            return 10   # HTLEFT
        if near_right:
            return 11   # HTRIGHT
        if near_top:
            return 12   # HTTOP
        return 15       # HTBOTTOM

    # ---------------- 窗口几何记忆 ----------------
    def _clamp_to_screen(self) -> None:
        """显示器换了、分辨率变了，别把窗口丢在屏幕外找不回来。"""
        from PyQt5.QtWidgets import QApplication

        screen = QApplication.screenAt(self.frameGeometry().center())
        if screen is None:
            screen = QApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        width = min(self.width(), area.width())
        height = min(self.height(), area.height())
        self.resize(max(self.minimumWidth(), width), max(self.minimumHeight(), height))
        x = min(max(self.x(), area.left()), area.right() - self.width())
        y = min(max(self.y(), area.top()), area.bottom() - self.height())
        self.move(x, y)

    def _save_geometry(self) -> None:
        if not hasattr(self, "_settings") or self.isMinimized():
            return
        self._settings.setValue("maximized", self.isMaximized())
        if not (self.isMaximized() or self.isFullScreen()):
            self._settings.setValue("geometry", self.saveGeometry())

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        if hasattr(self, "_geo_timer"):
            self._geo_timer.start()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "_geo_timer"):
            self._geo_timer.start()
