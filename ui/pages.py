"""统计页与设置页。图表全部 QPainter 自绘，不引入 matplotlib。"""

from __future__ import annotations

from datetime import date

from PyQt5.QtCore import QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPen
from PyQt5.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from engine.domain.enums import Domain, Quadrant
from engine.domain.models import DayStats
from engine.domain.period import Period, range_of, shift_anchor

from .theme import C, QUADRANT_COLOR, font
from .widgets import fmt_minutes

SHORT_LABEL = {
    Quadrant.Q1: "重要且紧急",
    Quadrant.Q2: "重要不紧急",
    Quadrant.Q3: "紧急不重要",
    Quadrant.Q4: "不重要不紧急",
}


class DonutChart(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        # 统计页要同时塞下四个 KPI、环形图和占比对照，环太大就只能靠滚动看了
        self.setFixedSize(166, 166)
        self._stats: DayStats | None = None
        self._caption = "当日投入"

    def set_stats(self, stats: DayStats) -> None:
        self._stats = stats
        self.update()

    def set_caption(self, text: str) -> None:
        self._caption = text
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        side = min(self.width(), self.height()) - 14
        rect = QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)

        painter.setPen(Qt.NoPen)
        if not self._stats or self._stats.total_seconds <= 0:
            painter.setBrush(QColor("#1b1f27"))
            painter.drawEllipse(rect)
        else:
            start = 90 * 16
            for row in self._stats.quadrants:
                if row.ratio <= 0:
                    continue
                span = -row.ratio / 100 * 360 * 16
                painter.setBrush(QColor(QUADRANT_COLOR[row.quadrant]))
                painter.drawPie(rect, int(start), int(span))
                start += span

        inner = rect.adjusted(26, 26, -26, -26)
        painter.setBrush(QColor(C.SURFACE))
        painter.drawEllipse(inner)

        center = inner.center()
        text = fmt_minutes(self._stats.total_seconds) if self._stats else "0m"
        painter.setPen(QColor(C.TEXT))
        painter.setFont(font(17, bold=True, mono=True))
        painter.drawText(
            QRectF(center.x() - 60, center.y() - 18, 120, 20), Qt.AlignCenter, text
        )
        painter.setPen(QColor(C.MUTE))
        painter.setFont(font(10))
        painter.drawText(
            QRectF(center.x() - 60, center.y() + 3, 120, 14), Qt.AlignCenter, self._caption
        )


class TaskBars(QWidget):
    """预估 vs 实际。灰色轨道是全量，彩色是实际投入，竖线标出预估值。"""

    ROW = 42

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._rows: list[dict] = []
        self._empty_text = "这天还没有计时记录"
        self.setMinimumHeight(self.ROW)

    def set_empty_text(self, text: str) -> None:
        self._empty_text = text
        self.update()

    def set_rows(self, rows: list[dict], max_rows: int = 9) -> None:
        self._rows = rows[:max_rows]
        self.setMinimumHeight(max(self.ROW, self.ROW * len(self._rows)))
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        width = self.width()

        if not self._rows:
            painter.setPen(QColor(C.MUTE))
            painter.setFont(font(12))
            painter.drawText(self.rect(), Qt.AlignCenter, self._empty_text)
            return

        peak = max(
            max((r["actual_seconds"] or 0) for r in self._rows),
            max((r["estimated_seconds"] or 0) for r in self._rows),
            60,
        )

        for index, row in enumerate(self._rows):
            top = index * self.ROW
            color = QUADRANT_COLOR.get(row["quadrant"], C.Q2)
            actual = row["actual_seconds"] or 0
            estimate = row["estimated_seconds"]

            # 第一行：标题在左，数字在右，共用同一条基线上
            text_top = top + 3
            metrics = painter.fontMetrics()
            title = metrics.elidedText(row["title"], Qt.ElideRight, max(60, width - 150))
            painter.setFont(font(12))
            painter.setPen(QColor("#d3dae6"))
            painter.drawText(QRectF(0, text_top, max(60, width - 150), 14), Qt.AlignLeft | Qt.AlignVCenter, title)

            right = fmt_minutes(actual)
            if estimate:
                right += f" / {fmt_minutes(estimate)}"
            painter.setFont(font(10, mono=True))
            painter.setPen(QColor("#8d97a8"))
            painter.drawText(
                QRectF(width - 145, text_top, 145, 14), Qt.AlignRight | Qt.AlignVCenter, right
            )

            # 第二行：轨道 + 实际条 + 预估刻度
            track = QRectF(0, top + 23, width, 8)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#1b1f27"))
            painter.drawRoundedRect(track, 4, 4)

            bar = QRectF(0, top + 23, max(3.0, width * actual / peak), 8)
            painter.setBrush(QColor(color))
            painter.drawRoundedRect(bar, 4, 4)

            if estimate:
                x = width * estimate / peak
                painter.setPen(QPen(QColor(255, 255, 255, 90), 1))
                painter.drawLine(int(x), int(top + 20), int(x), int(top + 34))


class TargetBars(QWidget):
    """建议区间 vs 实际占比。深色带是四象限法给的区间，彩色竖线是今天的实际值。"""

    ROW = 32

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._stats: DayStats | None = None
        self.setMinimumHeight(self.ROW * 4)

    def set_stats(self, stats: DayStats) -> None:
        self._stats = stats
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self._stats:
            return

        width = self.width()
        for index, row in enumerate(self._stats.quadrants):
            top = index * self.ROW
            color = QUADRANT_COLOR[row.quadrant]

            painter.setFont(font(11))
            painter.setPen(QColor(C.DIM))
            painter.drawText(
                QRectF(0, top, width - 100, 15),
                Qt.AlignLeft | Qt.AlignVCenter,
                f"{row.quadrant.code} {SHORT_LABEL[row.quadrant]}",
            )

            painter.setFont(font(11, mono=True))
            painter.setPen(QColor(C.TEXT))
            painter.drawText(
                QRectF(width - 96, top, 42, 15),
                Qt.AlignRight | Qt.AlignVCenter,
                f"{row.ratio:.0f}%",
            )

            if row.seconds <= 0:
                tag, tag_color = "未投入", C.MUTE
            elif row.in_target:
                tag, tag_color = "正常", C.OK
            else:
                delta = row.ratio - (row.target_low + row.target_high) / 2
                tag = f"{delta:+.0f} pt"
                tag_color = C.Q1 if delta > 0 else C.WARN
            painter.setFont(font(10))
            painter.setPen(QColor(tag_color))
            painter.drawText(
                QRectF(width - 50, top, 50, 15), Qt.AlignRight | Qt.AlignVCenter, tag
            )

            track = QRectF(0, top + 17, width, 6)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#1b1f27"))
            painter.drawRoundedRect(track, 3, 3)

            band_x = width * row.target_low / 100
            band_w = width * (row.target_high - row.target_low) / 100
            painter.setBrush(QColor("#44546b"))
            painter.drawRoundedRect(QRectF(band_x, top + 17, max(3.0, band_w), 6), 3, 3)

            mark_x = width * min(100.0, max(0.0, row.ratio)) / 100
            painter.setPen(QPen(QColor(color), 2))
            painter.drawLine(int(mark_x), int(top + 14), int(mark_x), int(top + 26))


class StatsPage(QWidget):
    period_changed = pyqtSignal(str, object)   # period, anchor
    timelog_requested = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._period = Period.DAY
        self._anchor = date.today()
        self._today = date.today()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 12, 18, 14)
        outer.setSpacing(10)

        # 周期切换固定在顶部，不跟着内容滚走
        outer.addLayout(self._build_period_bar())

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        host = QWidget()
        root = QVBoxLayout(host)
        root.setContentsMargins(0, 0, 10, 0)
        root.setSpacing(11)

        kpis = QGridLayout()
        kpis.setSpacing(10)
        self.kpi_values: dict[str, QLabel] = {}
        self.kpi_notes: dict[str, QLabel] = {}

        for index, (key, label) in enumerate(
            [
                ("total", "实际投入"),
                ("done", "完成 / 总任务"),
                ("q2", "Q2 占比"),
                ("adhoc", "临时任务占用"),
            ]
        ):
            card = QFrame()
            card.setStyleSheet(
                f"QFrame{{background:{C.SURFACE2};border:1px solid {C.BORDER_SOFT};"
                "border-radius:11px;}}"
            )
            box = QVBoxLayout(card)
            box.setContentsMargins(14, 9, 14, 10)
            box.setSpacing(1)

            name = QLabel(label)
            name.setStyleSheet(f"color:{C.MUTE};font-size:11px;")
            box.addWidget(name)

            value = QLabel("-")
            value.setStyleSheet("font-size:22px;font-weight:600;")
            box.addWidget(value)

            note = QLabel("")
            note.setStyleSheet(f"color:{C.MUTE};font-size:10px;")
            box.addWidget(note)

            self.kpi_values[key] = value
            self.kpi_notes[key] = note
            kpis.addWidget(card, 0, index)

        root.addLayout(kpis)

        body = QHBoxLayout()
        body.setSpacing(22)

        left = QVBoxLayout()
        left.setSpacing(8)
        self.donut = DonutChart()
        left.addWidget(self.donut, 0)

        self.hint = QLabel("深色带 = 建议区间，竖线 = 今天实际")
        self.hint.setStyleSheet(f"color:{C.MUTE};font-size:10px;")
        self.hint.setAlignment(Qt.AlignCenter)
        left.addWidget(self.hint)

        self.targets = TargetBars()
        left.addWidget(self.targets)
        left.addStretch(1)

        left_host = QWidget()
        left_host.setLayout(left)
        left_host.setFixedWidth(300)
        body.addWidget(left_host, 0)

        right = QVBoxLayout()
        right.setSpacing(6)

        caption_row = QHBoxLayout()
        caption_row.setSpacing(8)
        self.bars_caption = QLabel("预估 vs 实际")
        self.bars_caption.setStyleSheet(f"color:{C.DIM};font-size:11px;")
        caption_row.addWidget(self.bars_caption)
        caption_row.addStretch(1)

        self.timelog_btn = QPushButton("补录 / 校正工时")
        self.timelog_btn.setCursor(Qt.PointingHandCursor)
        self.timelog_btn.setToolTip("忘了开计时、或者实际耗时对不上，从这里补")
        self.timelog_btn.clicked.connect(self.timelog_requested)
        caption_row.addWidget(self.timelog_btn)
        right.addLayout(caption_row)
        self.bars = TaskBars()
        right.addWidget(self.bars, 1)
        body.addLayout(right, 1)

        root.addLayout(body, 1)
        scroll.setWidget(host)
        outer.addWidget(scroll, 1)

    def _build_period_bar(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        bar.setSpacing(8)

        group = QFrame()
        group.setObjectName("SegGroup")
        group.setAttribute(Qt.WA_StyledBackground, True)
        gv = QHBoxLayout(group)
        gv.setContentsMargins(2, 2, 2, 2)
        gv.setSpacing(2)

        self.period_buttons: dict[Period, QPushButton] = {}
        for period in Period:
            btn = QPushButton(period.label)
            btn.setObjectName("SegBtn")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip({Period.DAY: "只看这一天", Period.WEEK: "本周一至周日",
                            Period.MONTH: "整月", Period.YEAR: "整年"}[period])
            btn.setChecked(period is Period.DAY)
            btn.clicked.connect(lambda _, p=period: self._choose_period(p))
            gv.addWidget(btn)
            self.period_buttons[period] = btn
        bar.addWidget(group)

        self.prev_btn = QPushButton("◀")
        self.prev_btn.setObjectName("DateNav")
        self.prev_btn.setToolTip("上一个周期")
        self.prev_btn.setCursor(Qt.PointingHandCursor)
        self.prev_btn.clicked.connect(lambda: self._step(-1))
        bar.addWidget(self.prev_btn)

        self.range_label = QLabel("")
        self.range_label.setObjectName("RangeTitle")
        bar.addWidget(self.range_label)

        self.next_btn = QPushButton("▶")
        self.next_btn.setObjectName("DateNav")
        self.next_btn.setToolTip("下一个周期")
        self.next_btn.setCursor(Qt.PointingHandCursor)
        self.next_btn.clicked.connect(lambda: self._step(1))
        bar.addWidget(self.next_btn)

        self.today_btn = QPushButton("回到现在")
        self.today_btn.setObjectName("TodayChip")
        self.today_btn.setCursor(Qt.PointingHandCursor)
        self.today_btn.clicked.connect(self._jump_today)
        bar.addWidget(self.today_btn)

        bar.addStretch(1)
        self.domain_chip = QLabel("")
        self.domain_chip.setObjectName("Chip")
        bar.addWidget(self.domain_chip)
        return bar

    # ---------------- 周期状态 ----------------
    @property
    def period(self) -> Period:
        return self._period

    @property
    def anchor(self) -> date:
        return self._anchor

    def set_anchor(self, day: date) -> None:
        """看板换了日子，统计跟着走 —— 但不主动重算，由主窗统一刷新。"""
        self._anchor = day
        self._sync_period_ui()

    def _choose_period(self, period: Period) -> None:
        self._period = period
        self._sync_period_ui()
        self.period_changed.emit(str(self._period), self._anchor)

    def _step(self, direction: int) -> None:
        self._anchor = shift_anchor(self._period, self._anchor, direction)
        self._sync_period_ui()
        self.period_changed.emit(str(self._period), self._anchor)

    def _jump_today(self) -> None:
        self._anchor = self._today
        self._sync_period_ui()
        self.period_changed.emit(str(self._period), self._anchor)

    def _sync_period_ui(self) -> None:
        span = range_of(self._period, self._anchor)
        for period, btn in self.period_buttons.items():
            btn.setChecked(period is self._period)
        self.range_label.setText(span.label)
        self.today_btn.setVisible(not span.contains(self._today))
        self.donut.set_caption(span.caption(self._today))
        self.donut.setToolTip(span.label)

    # ---------------- 渲染 ----------------
    def render(self, stats: DayStats, breakdown: list[dict], today: date, domain: Domain | None) -> None:
        self._today = today
        self._sync_period_ui()
        span = range_of(self._period, self._anchor)
        self.domain_chip.setText(domain.label if domain else "全部")

        self.donut.set_stats(stats)
        self.targets.set_stats(stats)
        self.bars.set_rows(breakdown)
        self.bars.set_empty_text(
            "这段时间还没有计时记录"
            if self._period is not Period.DAY
            else "这天还没有计时记录"
        )
        self.bars_caption.setText(f"预估 vs 实际 · {span.label}")
        self.hint.setText(
            "深色带 = 建议区间，竖线 = 这段时间实际"
            if self._period is not Period.DAY
            else "深色带 = 建议区间，竖线 = 今天实际"
        )

        self.kpi_values["total"].setText(fmt_minutes(stats.total_seconds))
        self.kpi_notes["total"].setText(f"预估 {fmt_minutes(stats.estimated_seconds)}")

        self.kpi_values["done"].setText(f"{stats.task_done} / {stats.task_total}")
        self.kpi_notes["done"].setText(f"完成率 {stats.completion_rate:.0f}%")

        q2 = next((r for r in stats.quadrants if r.quadrant is Quadrant.Q2), None)
        if q2 is not None:
            self.kpi_values["q2"].setText(f"{q2.ratio:.0f}%")
            self.kpi_values["q2"].setStyleSheet(
                f"font-size:22px;font-weight:600;color:{C.OK if q2.in_target else C.Q2};"
            )
            self.kpi_notes["q2"].setText(f"建议 {q2.target_low:.0f}-{q2.target_high:.0f}%")

        self.kpi_values["adhoc"].setText(f"{stats.adhoc_ratio:.0f}%")
        self.kpi_notes["adhoc"].setText(f"{fmt_minutes(stats.adhoc_seconds)} 被打断")


class SettingsPage(QWidget):
    settings_changed = pyqtSignal(dict)
    open_report = pyqtSignal()
    open_data_dir = pyqtSignal()
    backup_now = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 12, 18, 12)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        host = QWidget()
        box = QVBoxLayout(host)
        box.setContentsMargins(0, 0, 10, 0)
        box.setSpacing(0)

        self.close_to_tray = QCheckBox("关闭窗口时退到托盘，浮窗继续计时")
        self.close_to_tray.setChecked(True)
        self.close_to_tray.stateChanged.connect(self._emit)

        self.auto_report = QCheckBox("每到整点与跨天时自动重写当月台账")
        self.auto_report.setChecked(True)
        self.auto_report.stateChanged.connect(self._emit)

        self.autostart = QCheckBox("随 Windows 登录自动启动")
        self.autostart.setChecked(False)
        self.autostart.stateChanged.connect(self._emit)

        box.addWidget(self._row("关闭行为", "提醒间隔与停留时长已移到「桌面与提醒」页", self.close_to_tray))
        box.addWidget(self._row("自动台账", "", self.auto_report))
        box.addWidget(
            self._row(
                "开机自启动",
                "开机后静默缩进托盘、不弹窗；浮窗与提醒照常工作。写在当前用户的注册表 Run 键里，不需要管理员权限。",
                self.autostart,
            )
        )

        data_row = QWidget()
        dr = QHBoxLayout(data_row)
        dr.setContentsMargins(2, 12, 2, 12)
        key = QLabel("数据目录")
        key.setObjectName("SettingKey")
        dr.addWidget(key)
        dr.addStretch(1)
        self.path_label = QLabel("")
        self.path_label.setObjectName("PathBox")
        dr.addWidget(self.path_label)
        box.addWidget(data_row)

        report_row = QWidget()
        rr = QHBoxLayout(report_row)
        rr.setContentsMargins(2, 6, 2, 12)
        note = QLabel("月报只重写 AUTO 标记之间的内容，你手写的复盘不会被覆盖")
        note.setObjectName("SettingNote")
        rr.addWidget(note)
        rr.addStretch(1)
        open_btn = QPushButton("打开当月台账")
        open_btn.clicked.connect(self.open_report)
        rr.addWidget(open_btn)
        box.addWidget(report_row)

        backup_row = QWidget()
        br = QHBoxLayout(backup_row)
        br.setContentsMargins(2, 6, 2, 12)
        tip = QLabel(
            "升级只换 exe，data 目录原样保留；每次启动都会检查，跨天自动留一份备份，"
            "版本变了先存一份「升级前」快照"
        )
        tip.setObjectName("SettingNote")
        tip.setWordWrap(True)
        br.addWidget(tip, 1)
        folder_btn = QPushButton("打开数据目录")
        folder_btn.clicked.connect(self.open_data_dir)
        br.addWidget(folder_btn)
        backup_btn = QPushButton("立即备份")
        backup_btn.clicked.connect(self.backup_now)
        br.addWidget(backup_btn)
        box.addWidget(backup_row)

        box.addStretch(1)
        scroll.setWidget(host)
        outer.addWidget(scroll)

    def _row(self, title: str, note: str, control: QWidget, suffix: str = "") -> QWidget:
        row = QFrame()
        row.setObjectName("SettingRow")
        row.setAttribute(Qt.WA_StyledBackground, True)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(2, 12, 2, 12)

        col = QVBoxLayout()
        col.setSpacing(1)
        key = QLabel(title)
        key.setObjectName("SettingKey")
        col.addWidget(key)
        if note:
            sub = QLabel(note)
            sub.setObjectName("SettingNote")
            col.addWidget(sub)
        layout.addLayout(col, 1)
        layout.addWidget(control)
        if suffix:
            unit = QLabel(suffix)
            unit.setStyleSheet(f"color:{C.MUTE};font-size:11px;")
            layout.addWidget(unit)
        return row

    def set_paths(self, data_dir: str, report_name: str) -> None:
        self.path_label.setText(f"{data_dir}   （{report_name}）")

    def load(self, values: dict) -> None:
        self.close_to_tray.setChecked(bool(values.get("close_to_tray", True)))
        self.auto_report.setChecked(bool(values.get("auto_report", True)))
        self.set_autostart(bool(values.get("autostart", False)))

    def set_autostart(self, enabled: bool) -> None:
        """写注册表失败时由主窗回滚勾选状态，不触发二次保存。"""
        self.autostart.blockSignals(True)
        self.autostart.setChecked(bool(enabled))
        self.autostart.blockSignals(False)

    def values(self) -> dict:
        return {
            "close_to_tray": self.close_to_tray.isChecked(),
            "auto_report": self.auto_report.isChecked(),
            "autostart": self.autostart.isChecked(),
        }

    def _emit(self) -> None:
        self.settings_changed.emit(self.values())


class DisplayPage(QWidget):
    """桌面浮窗与右下角提醒的入口页。

    这两个是真实的置顶浮层，不随主窗显隐。以前它们只在"开始任务 / 到点"时出现，
    用户在主窗里找不到，所以这里给出内嵌的真实预览 + 立即试一次 + 参数调节。
    """

    preview_overlay = pyqtSignal()
    preview_toast = pyqtSignal()
    reminder_changed = pyqtSignal(int, int, bool)   # interval_minutes, display_seconds, enabled
    reset_overlay_pos = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        from .overlay import CountdownOverlay, ReminderToast

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 14, 18, 14)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        host = QWidget()
        body = QVBoxLayout(host)
        body.setContentsMargins(0, 0, 10, 0)
        body.setSpacing(12)

        row = QHBoxLayout()
        row.setSpacing(12)

        # ---------------- 左：计时浮窗 ----------------
        left = QFrame()
        left.setObjectName("CardPanel")
        left.setAttribute(Qt.WA_StyledBackground, True)
        lv = QVBoxLayout(left)
        lv.setContentsMargins(16, 13, 16, 13)
        lv.setSpacing(0)
        lv.addLayout(self._head("桌面倒计时浮窗", "置顶 · 不进任务栏"))
        lv.addWidget(self._sub("开始任务就出现在桌面右上角，可拖到任意位置，下次在原地出现。"))
        lv.addSpacing(10)

        stage = QFrame()
        stage.setObjectName("PreviewStage")
        stage.setAttribute(Qt.WA_StyledBackground, True)
        stage.setMinimumHeight(158)
        sv = QVBoxLayout(stage)
        sv.setContentsMargins(0, 14, 0, 14)
        self.overlay_preview = CountdownOverlay(embedded=True)
        sv.addWidget(self.overlay_preview, 0, Qt.AlignHCenter)
        lv.addWidget(stage)
        lv.addSpacing(8)

        self.overlay_note = QLabel("")
        self.overlay_note.setObjectName("CardNote")
        lv.addWidget(self.overlay_note)

        acts = QHBoxLayout()
        acts.setSpacing(7)
        for text, handler in [
            ("在桌面显示一次", self.preview_overlay.emit),
            ("复位位置", self.reset_overlay_pos.emit),
        ]:
            btn = QPushButton(text)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(handler)
            acts.addWidget(btn)
        acts.addStretch(1)
        lv.addLayout(acts)
        lv.addStretch(1)

        # ---------------- 右：右下角提醒 ----------------
        right = QFrame()
        right.setObjectName("CardPanel")
        right.setAttribute(Qt.WA_StyledBackground, True)
        rv = QVBoxLayout(right)
        rv.setContentsMargins(16, 13, 16, 13)
        rv.setSpacing(0)
        rv.addLayout(self._head("右下角提醒", "定时弹出 · 自动收起"))
        rv.addWidget(self._sub("有任务在计时就报剩余时间；没有就推「下一个」。点卡片即可开始。"))
        rv.addSpacing(10)

        stage2 = QFrame()
        stage2.setObjectName("PreviewStage")
        stage2.setAttribute(Qt.WA_StyledBackground, True)
        stage2.setMinimumHeight(158)
        s2 = QVBoxLayout(stage2)
        s2.setContentsMargins(0, 12, 0, 12)
        self.toast_preview = ReminderToast(embedded=True)
        s2.addWidget(self.toast_preview, 0, Qt.AlignHCenter)
        rv.addWidget(stage2)
        rv.addSpacing(10)

        params = QHBoxLayout()
        params.setSpacing(7)

        self.remind_on = QCheckBox("定时提醒")
        self.remind_on.setChecked(True)
        self.remind_on.setToolTip("关掉之后右下角不再定时弹卡；「立即弹一次」仍然可用")
        self.remind_on.stateChanged.connect(self._on_enabled_changed)
        params.addWidget(self.remind_on)
        params.addSpacing(6)

        self.interval = QSpinBox()
        self.interval.setRange(1, 240)
        self.interval.setValue(15)
        self.interval.setFixedWidth(58)
        self.interval.setAlignment(Qt.AlignRight)
        self.interval.valueChanged.connect(self._emit_reminder)
        params.addWidget(self._label("每"))
        params.addWidget(self.interval)
        params.addWidget(self._label("分钟一次 · 停留"))

        self.display = QSpinBox()
        self.display.setRange(5, 300)
        self.display.setValue(30)
        self.display.setFixedWidth(58)
        self.display.setAlignment(Qt.AlignRight)
        self.display.valueChanged.connect(self._emit_reminder)
        params.addWidget(self.display)
        params.addWidget(self._label("秒"))
        params.addStretch(1)
        rv.addLayout(params)
        rv.addSpacing(8)

        row2 = QHBoxLayout()
        row2.setSpacing(7)
        fire = QPushButton("立即弹一次")
        fire.setObjectName("Primary")
        fire.setCursor(Qt.PointingHandCursor)
        fire.clicked.connect(self.preview_toast.emit)
        row2.addWidget(fire)

        self.next_due = QLabel("")
        self.next_due.setObjectName("CardNote")
        row2.addWidget(self.next_due, 1)
        rv.addLayout(row2)
        rv.addStretch(1)

        row.addWidget(left, 1)
        row.addWidget(right, 1)
        body.addLayout(row)

        # ---------------- 规则说明 ----------------
        tips = QFrame()
        tips.setObjectName("CardPanel")
        tips.setAttribute(Qt.WA_StyledBackground, True)
        tv = QVBoxLayout(tips)
        tv.setContentsMargins(16, 12, 16, 12)
        tv.setSpacing(4)
        tv.addWidget(self._sub("这三条决定了它会烦你到什么程度"))
        for text in [
            "有进行中任务 → 只报剩余时间，不催你换任务。",
            "没有进行中任务 → 推下一个待办（按 Q1→Q4，象限内按计划时刻）。",
            "点「稍后 5 分钟」只推迟这一次，不改提醒间隔。",
        ]:
            line = QLabel("·  " + text)
            line.setObjectName("CardNote")
            tv.addWidget(line)
        body.addWidget(tips)

        body.addStretch(1)
        scroll.setWidget(host)
        outer.addWidget(scroll)

    # ---------------- 小工具 ----------------
    def _head(self, title: str, tag: str) -> QHBoxLayout:
        box = QHBoxLayout()
        box.setSpacing(8)
        label = QLabel(title)
        label.setObjectName("CardTitle")
        box.addWidget(label)
        pill = QLabel(tag)
        pill.setObjectName("Tag")
        box.addWidget(pill)
        box.addStretch(1)
        return box

    def _sub(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("CardSub")
        label.setWordWrap(True)
        return label

    def _label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setStyleSheet(f"color:{C.MUTE};font-size:11px;")
        return label

    def _emit_reminder(self) -> None:
        self.reminder_changed.emit(
            self.interval.value(), self.display.value(), self.remind_on.isChecked()
        )

    def _on_enabled_changed(self) -> None:
        self._sync_enabled_ui()
        self._emit_reminder()

    def _sync_enabled_ui(self) -> None:
        on = self.remind_on.isChecked()
        self.interval.setEnabled(on)
        self.display.setEnabled(on)

    # ---------------- 数据 ----------------
    def load_reminder(self, interval: int, display: int, enabled: bool = True) -> None:
        for widget, value in ((self.interval, interval), (self.display, display)):
            widget.blockSignals(True)
            widget.setValue(int(value))
            widget.blockSignals(False)
        self.remind_on.blockSignals(True)
        self.remind_on.setChecked(bool(enabled))
        self.remind_on.blockSignals(False)
        self._sync_enabled_ui()

    def set_samples(self, overlay_state, reminder, note: str, next_due: str) -> None:
        """用真实或示例数据刷新两侧预览。"""
        if overlay_state is not None:
            remaining = (
                overlay_state.planned_minutes * 60 - overlay_state.elapsed_seconds
                if overlay_state.planned_minutes
                else overlay_state.elapsed_seconds
            )
            self.overlay_preview.update_state(overlay_state, remaining)
        self.overlay_note.setText(note)

        if reminder is not None:
            self.toast_preview.fill(reminder)
            self.toast_preview.show()
        self.next_due.setText(next_due)

