"""补录与校正工时。

两个很具体的场景：
- 忙起来忘了点「开始」，做完才发现这天一片空白；
- 事情压根没进过四象限，事后才想起来要记一笔。

界面只干两件事：把这天这条任务的时间列出来，让你增 / 改 / 删。
所有计算都在引擎里，界面不自己算账 —— 不然一改口径就得改两处。
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from PyQt5.QtCore import QDate, QTime, Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from engine.api import Engine, TimeLogError
from engine.domain.enums import Domain, Quadrant
from engine.domain.models import Task, TimeLogEntry
from engine.domain.period import Period

from .theme import C, DIALOG_QSS
from .widgets import fmt_minutes

LIST_HEIGHT = 186


class TimeLogRow(QFrame):
    """一条工时记录：几点到几点、多久、是计时还是补录。"""

    edit_requested = pyqtSignal(str)
    remove_requested = pyqtSignal(str)

    def __init__(self, entry: TimeLogEntry, parent=None) -> None:
        super().__init__(parent)
        self.session_id = entry.session_id
        self.setObjectName("LogRow")
        self.setProperty("manual", "true" if entry.is_manual else "false")
        self.setAttribute(Qt.WA_StyledBackground, True)

        row = QHBoxLayout(self)
        row.setContentsMargins(11, 6, 7, 6)
        row.setSpacing(9)

        if entry.is_running:
            when = f"{entry.started_at:%H:%M} → 进行中"
        else:
            when = f"{entry.started_at:%H:%M} → {entry.ended_at:%H:%M}"
        clock = QLabel(when)
        clock.setObjectName("LogWhen")
        row.addWidget(clock)

        span = QLabel(fmt_minutes(entry.seconds))
        span.setObjectName("LogSpan")
        span.setFixedWidth(46)
        span.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        row.addWidget(span)

        tag = QLabel("补录" if entry.is_manual else "计时")
        tag.setObjectName("LogTag")
        tag.setToolTip(
            "这条是事后补记或改过的"
            if entry.is_manual
            else "计时器原样记录的区间"
        )
        row.addWidget(tag)

        row.addStretch(1)

        if entry.is_running:
            note = QLabel("先结束再改")
            note.setObjectName("LogSpan")
            row.addWidget(note)
            return

        for text, tip, signal in (
            ("改", "按这条的起止重填下面的表单", self.edit_requested),
            ("删", "这条记录作废，时间不再计入", self.remove_requested),
        ):
            btn = QPushButton(text)
            btn.setObjectName("LogBtn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _, s=signal: s.emit(self.session_id))
            row.addWidget(btn)


class TimeLogDialog(QDialog):
    """补录 / 校正工时。task 为空时先在下拉里挑一条，或现场新建。"""

    changed = pyqtSignal()

    def __init__(
        self,
        engine: Engine,
        parent=None,
        task: Task | None = None,
        day: date | None = None,
        domain: Domain | None = None,
    ) -> None:
        super().__init__(parent)
        self._engine = engine
        self._task = task
        self._fixed_task = task is not None
        self._domain = domain or (task.domain if task else engine.active_domain) or Domain.WORK
        self._editing: str | None = None
        self._entries: list[TimeLogEntry] = []

        self.setWindowTitle("补录 / 校正工时")
        self.setMinimumWidth(540)
        self.setStyleSheet(DIALOG_QSS)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 15, 18, 14)
        root.setSpacing(9)

        root.addLayout(self._build_task_row())
        self.summary = QLabel("")
        self.summary.setObjectName("LogTotal")
        self.summary.setWordWrap(True)
        root.addWidget(self.summary)

        root.addWidget(self._build_list())
        root.addWidget(self._build_form())
        root.addLayout(self._build_actions())

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.button(QDialogButtonBox.Close).setText("关闭")
        buttons.rejected.connect(self.accept)
        root.addWidget(buttons)

        self._sync_day(day or engine.now().date())
        self._reload()

    # ---------------- 构造 ----------------
    def _build_task_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)

        key = QLabel("任务")
        key.setFixedWidth(30)
        row.addWidget(key)

        self.task_box: QComboBox | None = None
        self.task_label: QLabel | None = None
        if self._fixed_task:
            name = QLabel(f"{self._task.quadrant.code}  {self._task.title}")
            name.setWordWrap(True)
            name.setStyleSheet(f"color:{C.TEXT};font-size:13px;")
            row.addWidget(name, 1)
            self.task_label = name
        else:
            self.task_box = QComboBox()
            self.task_box.setMinimumWidth(300)
            self.task_box.currentIndexChanged.connect(lambda _: self._reload())
            row.addWidget(self.task_box, 1)
            add = QPushButton("＋ 新任务")
            add.setToolTip("这条活还没进四象限：先建一条，再补时间")
            add.setCursor(Qt.PointingHandCursor)
            add.clicked.connect(self._new_task)
            row.addWidget(add)

        return row

    def _build_list(self) -> QWidget:
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFixedHeight(LIST_HEIGHT)

        host = QWidget()
        self.log_layout = QVBoxLayout(host)
        self.log_layout.setContentsMargins(0, 0, 6, 0)
        self.log_layout.setSpacing(5)
        self.log_layout.addStretch(1)
        self.scroll.setWidget(host)
        return self.scroll

    def _build_form(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("LogRow")
        panel.setAttribute(Qt.WA_StyledBackground, True)
        box = QVBoxLayout(panel)
        box.setContentsMargins(11, 9, 11, 10)
        box.setSpacing(7)

        row = QHBoxLayout()
        row.setSpacing(7)
        row.addWidget(self._label("日期"))
        self.day_edit = QDateEdit()
        self.day_edit.setCalendarPopup(True)
        self.day_edit.setDisplayFormat("yyyy-MM-dd")
        self.day_edit.setFixedWidth(112)
        self.day_edit.dateChanged.connect(self._on_day_changed)
        row.addWidget(self.day_edit)

        row.addSpacing(4)
        row.addWidget(self._label("开始"))
        self.start_edit = QTimeEdit()
        self.start_edit.setDisplayFormat("HH:mm")
        self.start_edit.setFixedWidth(76)
        row.addWidget(self.start_edit)

        row.addSpacing(4)
        row.addWidget(self._label("做了"))
        self.minutes = QSpinBox()
        self.minutes.setRange(1, 24 * 60)
        self.minutes.setSingleStep(5)
        self.minutes.setValue(30)
        self.minutes.setSuffix(" 分钟")
        self.minutes.setAlignment(Qt.AlignRight)
        self.minutes.setFixedWidth(96)
        row.addWidget(self.minutes)

        self.end_hint = QLabel("")
        self.end_hint.setObjectName("LogSpan")
        row.addWidget(self.end_hint)
        row.addStretch(1)
        box.addLayout(row)

        self.minutes.valueChanged.connect(self._sync_end_hint)
        self.start_edit.timeChanged.connect(self._sync_end_hint)

        tip = QLabel("补录的含义是「这段时间我在做这件事」，和已有记录会自动去重，不会重复计时。")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{C.MUTE};font-size:10px;")
        box.addWidget(tip)
        return panel

    def _build_actions(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(7)

        self.submit_btn = QPushButton("记这一笔")
        self.submit_btn.setObjectName("Primary")
        self.submit_btn.setCursor(Qt.PointingHandCursor)
        self.submit_btn.clicked.connect(self._submit)
        row.addWidget(self.submit_btn)

        self.cancel_btn = QPushButton("取消修改")
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn.clicked.connect(self._cancel_edit)
        self.cancel_btn.setVisible(False)
        row.addWidget(self.cancel_btn)

        row.addStretch(1)

        hint = self._label("这天总共")
        row.addWidget(hint)
        self.total_spin = QSpinBox()
        self.total_spin.setRange(0, 24 * 60)
        self.total_spin.setSingleStep(10)
        self.total_spin.setSuffix(" 分钟")
        self.total_spin.setAlignment(Qt.AlignRight)
        self.total_spin.setFixedWidth(96)
        row.addWidget(self.total_spin)

        apply_total = QPushButton("设为总额")
        apply_total.setToolTip("回忆有偏差时最快：直接把这天的时间改成这个数")
        apply_total.setCursor(Qt.PointingHandCursor)
        apply_total.clicked.connect(self._apply_total)
        row.addWidget(apply_total)
        return row

    @staticmethod
    def _label(text: str) -> QLabel:
        label = QLabel(text)
        label.setStyleSheet(f"color:{C.DIM};font-size:11px;")
        return label

    # ---------------- 状态 ----------------
    def _current_task(self) -> Task | None:
        if self._fixed_task:
            return self._task
        if self.task_box is None:
            return None
        task_id = self.task_box.currentData()
        if not task_id:
            return None
        return next(
            (
                t
                for t in self._engine.list_tasks(self._day, self._domain, Period.DAY)
                if t.id == task_id
            ),
            None,
        )

    def _sync_day(self, day: date) -> None:
        self._day = day
        self.day_edit.blockSignals(True)
        self.day_edit.setDate(QDate(day.year, day.month, day.day))
        self.day_edit.blockSignals(False)

        if self.task_box is not None:
            keep = self.task_box.currentData()
            self.task_box.blockSignals(True)
            self.task_box.clear()
            self.task_box.addItem("（先选一条任务，或点右边新建）", None)
            for task in self._engine.list_tasks(day, self._domain, Period.DAY):
                self.task_box.addItem(f"{task.quadrant.code}  {task.title}", task.id)
            if keep:
                index = self.task_box.findData(keep)
                if index >= 0:
                    self.task_box.setCurrentIndex(index)
            self.task_box.blockSignals(False)

        # 默认给"过去的半小时"：补录几乎都是刚做完才想起来，给未来只会一点就报错
        now = self._engine.now()
        if day == now.date():
            start = (now - timedelta(minutes=30)).time()
            if now.hour == 0 and now.minute < 30:
                start = time.min
        else:
            start = time(9, 0)
        self.start_edit.setTime(QTime(start.hour, start.minute))
        self._sync_end_hint()

    def _on_day_changed(self, _value) -> None:
        self._day = self.day_edit.date().toPyDate()
        if self.task_box is not None:
            self._sync_day(self._day)
        self._cancel_edit()
        self._reload()

    def _sync_end_hint(self, *_args) -> None:
        start = self.start_edit.time()
        minutes = self.minutes.value()
        total = start.addSecs(minutes * 60)
        crosses = start.hour() * 60 + start.minute() + minutes > 24 * 60
        if crosses:
            text, warn = "跨到第二天了，请拆开记", True
        else:
            day = self.day_edit.date().toPyDate()
            end_at = datetime.combine(day, time(total.hour(), total.minute()))
            if end_at > self._engine.now():
                text, warn = "结束时刻还没到，把开始时刻往前挪", True
            else:
                text, warn = f"到 {total.toString('HH:mm')} 结束", False
        self.end_hint.setText(text)
        self.end_hint.setStyleSheet(f"color:{C.WARN if warn else C.MUTE};font-size:10px;")

    # ---------------- 渲染 ----------------
    def _reload(self) -> None:
        while self.log_layout.count() > 1:
            item = self.log_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

        task = self._current_task()
        self._entries = [] if task is None else self._engine.timelog_entries(task.id, self._day)

        if not self._entries:
            empty = QLabel(
                "这天还没有记录。选好开始时刻和时长，点「记这一笔」补上。"
                if task is not None
                else "先在上面选一条任务 —— 或者点「＋ 新任务」把没入册的活补进来。"
            )
            empty.setObjectName("LogEmpty")
            empty.setAlignment(Qt.AlignCenter)
            empty.setWordWrap(True)
            self.log_layout.insertWidget(0, empty)
        else:
            for index, entry in enumerate(self._entries):
                row = TimeLogRow(entry)
                row.edit_requested.connect(self._begin_edit)
                row.remove_requested.connect(self._remove)
                self.log_layout.insertWidget(index, row)

        self._render_summary(task)

    def _render_summary(self, task: Task | None) -> None:
        if task is None:
            self.summary.setText("选一条任务后，这里显示它这天的记录")
            self.total_spin.setValue(0)
            self.submit_btn.setEnabled(False)
            return

        self.submit_btn.setEnabled(True)
        total = self._engine.timelog_day_seconds(task.id, self._day)
        manual = sum(e.seconds for e in self._entries if e.is_manual)
        pieces = [f"这天已记 {fmt_minutes(total)}"]
        if task.estimated_minutes:
            pieces.append(f"预估 {task.estimated_minutes}m")
        if total and task.estimated_minutes:
            diff = total - task.estimated_minutes * 60
            if abs(diff) >= 60:
                pieces.append(
                    ("超出预估 " + fmt_minutes(diff))
                    if diff > 0
                    else ("比预估少 " + fmt_minutes(-diff))
                )
        if manual and manual != total:
            pieces.append(f"其中补录 {fmt_minutes(manual)}")
        if not self._entries:
            pieces.append("还没有记录")
        self.summary.setText("  ·  ".join(pieces))

        if self._editing is None:
            self.total_spin.blockSignals(True)
            self.total_spin.setValue(total // 60)
            self.total_spin.blockSignals(False)

    # ---------------- 动作 ----------------
    def _new_task(self) -> None:
        title, ok = QInputDialog.getText(
            self, "新建任务", "这条活叫什么？（默认放进 Q2 重要不紧急）"
        )
        if not ok or not title.strip():
            return
        task = self._engine.add_task(
            title.strip(),
            Quadrant.Q2,
            day=self._day,
            domain=self._domain,
            scope=Period.DAY,
        )
        if self.task_box is not None:
            self._sync_day(self._day)
            index = self.task_box.findData(task.id)
            if index >= 0:
                self.task_box.setCurrentIndex(index)
        self._reload()
        self.changed.emit()

    def _begin_edit(self, session_id: str) -> None:
        entry = next((e for e in self._entries if e.session_id == session_id), None)
        if entry is None or entry.is_running:
            return
        self._editing = session_id
        self.day_edit.blockSignals(True)
        self.day_edit.setDate(QDate(entry.started_at.year, entry.started_at.month, entry.started_at.day))
        self.day_edit.blockSignals(False)
        self.start_edit.setTime(QTime(entry.started_at.hour, entry.started_at.minute))
        self.minutes.setValue(max(1, round(entry.seconds / 60)))
        self.submit_btn.setText("保存修改")
        self.cancel_btn.setVisible(True)
        self.start_edit.setFocus()

    def _cancel_edit(self) -> None:
        self._editing = None
        self.submit_btn.setText("记这一笔")
        self.cancel_btn.setVisible(False)

    def _submit(self) -> None:
        task = self._current_task()
        if task is None:
            QMessageBox.information(self, "还没选任务", "先选一条任务，或者点「＋ 新任务」。")
            return

        day = self.day_edit.date().toPyDate()
        start = self.start_edit.time().toPyTime()
        minutes = self.minutes.value()
        try:
            if self._editing:
                self._engine.timelog_update(self._editing, day, start, minutes)
            else:
                self._engine.timelog_add(task.id, day, start, minutes)
        except TimeLogError as error:
            QMessageBox.warning(self, "记不上", str(error))
            return

        self._cancel_edit()
        self._reload()
        self.changed.emit()

    def _remove(self, session_id: str) -> None:
        entry = next((e for e in self._entries if e.session_id == session_id), None)
        if entry is None:
            return
        span = fmt_minutes(entry.seconds)
        answer = QMessageBox.question(
            self,
            "删掉这条记录",
            f"删除后这 {span} 不再计入统计，确定吗？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        try:
            self._engine.timelog_delete(session_id)
        except TimeLogError as error:
            QMessageBox.warning(self, "删不掉", str(error))
            return
        if self._editing == session_id:
            self._cancel_edit()
        self._reload()
        self.changed.emit()

    def _apply_total(self) -> None:
        task = self._current_task()
        if task is None:
            return
        minutes = self.total_spin.value()
        try:
            actual = self._engine.timelog_set_day_total(task.id, self._day, minutes)
        except TimeLogError as error:
            QMessageBox.warning(self, "改不动", str(error))
            return
        self._cancel_edit()
        self._reload()
        self.changed.emit()
        if actual != minutes:
            QMessageBox.information(
                self,
                "已按能放下的时长记",
                f"这天只放得下 {actual} 分钟，已经记成 {fmt_minutes(actual * 60)}。",
            )
