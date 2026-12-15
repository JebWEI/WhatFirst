"""任务池页面：先接住，再判断。

这一页刻意不做象限、不做计时 —— 它只回答"手里压着哪些还没安排的事"。
安排的动作统一走「排进日程」，落到四象限里才成为承诺。

页面本身不碰引擎：它只发信号说"用户点了什么"，由主窗去调 Engine 再把数据喂回来。
"""

from __future__ import annotations

from datetime import date, datetime

from PyQt5.QtCore import QDateTime, Qt, pyqtSignal
from PyQt5.QtGui import QFontMetrics
from PyQt5.QtWidgets import (
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from engine.domain.enums import Domain, PoolStatus
from engine.domain.models import PoolItem

from .theme import C


def _elide(text: str, widget: QWidget, width: int) -> str:
    metrics = QFontMetrics(widget.font())
    return metrics.elidedText(text, Qt.ElideRight, max(40, width))


class PoolCard(QFrame):
    """池里的一条。左键双击编辑，右键有全部动作。"""

    action = pyqtSignal(str, str)   # action, item_id

    def __init__(self, item: PoolItem, today: date, parent=None) -> None:
        super().__init__(parent)
        self.item_id = item.id
        self._item = item
        self.setObjectName("PoolCard")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setCursor(Qt.PointingHandCursor)

        root = QVBoxLayout(self)
        root.setContentsMargins(13, 9, 11, 9)
        root.setSpacing(3)

        top = QHBoxLayout()
        top.setSpacing(7)

        status = QLabel(item.status.label)
        status.setObjectName("PoolStatus")
        status.setProperty("status", str(item.status))
        top.addWidget(status, 0, Qt.AlignTop)

        self.title = QLabel(item.title)
        self.title.setObjectName("PoolTitle")
        self.title.setWordWrap(True)
        self.title.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        top.addWidget(self.title, 1)

        if item.domain is Domain.LIFE:
            tag = QLabel("生活")
            tag.setObjectName("PoolDomain")
            tag.setProperty("domain", "life")
            top.addWidget(tag, 0, Qt.AlignTop)

        plan = QPushButton("排进日程")
        plan.setObjectName("PoolPlanBtn")
        plan.setCursor(Qt.PointingHandCursor)
        plan.setToolTip("选一个象限和日期，把它变成当天的任务")
        plan.clicked.connect(lambda: self.action.emit("plan", self.item_id))
        top.addWidget(plan, 0, Qt.AlignTop)

        root.addLayout(top)

        if item.content:
            body = QLabel(item.content)
            body.setObjectName("PoolContent")
            body.setWordWrap(True)
            body.setMaximumHeight(32)
            root.addWidget(body)

        meta = QHBoxLayout()
        meta.setSpacing(10)
        for text, tip in self._meta_parts(item, today):
            label = QLabel(text)
            label.setObjectName("PoolMeta")
            label.setToolTip(tip)
            meta.addWidget(label)
        meta.addStretch(1)
        root.addLayout(meta)

    @staticmethod
    def _meta_parts(item: PoolItem, today: date) -> list[tuple[str, str]]:
        parts: list[tuple[str, str]] = []
        if item.project_text:
            parts.append((item.project_text, "项目 / OA 号"))
        if item.assigner:
            parts.append((f"派：{item.assigner}", "指派人"))
        if item.candidate:
            parts.append((f"接：{item.candidate}", "意向人"))
        submitted = item.submitted_at.strftime("%m-%d %H:%M")
        parts.append((f"提交 {submitted}", "提交时间"))
        days = item.waiting_days(today)
        if days >= 1:
            parts.append((f"已等 {days} 天", "在任务池里停留的天数，越久越该做决定"))
        elif item.status is PoolStatus.PLANNED and item.planned_day:
            parts.append((f"排在 {item.planned_day.isoformat()}", "已排进那天的四象限"))
        return parts

    # ---------------- 交互 ----------------
    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self.action.emit("edit", self.item_id)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = QMenu(self)
        menu.setStyleSheet(
            f"QMenu{{background:{C.SURFACE3};border:1px solid {C.BORDER};border-radius:8px;padding:5px;}}"
            f"QMenu::item{{padding:5px 22px 5px 14px;border-radius:5px;font-size:12px;}}"
            f"QMenu::item:selected{{background:{C.SURFACE4};}}"
        )
        menu.addAction("编辑", lambda: self.action.emit("edit", self.item_id))
        menu.addAction("排进日程…", lambda: self.action.emit("plan", self.item_id))
        menu.addSeparator()
        if self._item.status is PoolStatus.WAITING:
            menu.addAction("先归档（不排了）", lambda: self.action.emit("archive", self.item_id))
        else:
            menu.addAction("放回待安排", lambda: self.action.emit("reopen", self.item_id))
        menu.addSeparator()
        menu.addAction("删除", lambda: self.action.emit("delete", self.item_id))
        menu.exec_(event.globalPos())


class PoolDialog(QDialog):
    """新建 / 编辑池条目。字段就是领导交活时手上有的那几样。"""

    def __init__(self, parent=None, item: PoolItem | None = None, domain: Domain = Domain.WORK):
        super().__init__(parent)
        self._item = item
        self.setWindowTitle("编辑任务池条目" if item else "记录一条任务")
        self.setMinimumWidth(460)
        self.setStyleSheet(
            f"QDialog{{background:{C.SURFACE};}}"
            f"QLabel{{color:{C.TEXT2};font-size:12px;}}"
            f"QLineEdit{{background:{C.SURFACE2};border:1px solid {C.BORDER};"
            f"border-radius:7px;padding:6px 8px;color:{C.TEXT};}}"
            f"QPlainTextEdit{{background:{C.SURFACE2};border:1px solid {C.BORDER};"
            f"border-radius:7px;padding:6px;color:{C.TEXT};font-size:12px;}}"
            f"QComboBox{{background:{C.SURFACE2};border:1px solid {C.BORDER};"
            f"border-radius:7px;padding:5px 8px;color:{C.TEXT};}}"
            f"QComboBox QAbstractItemView{{background:{C.SURFACE3};color:{C.TEXT};"
            f"border:1px solid {C.BORDER};selection-background-color:{C.SURFACE4};}}"
            f"QDateTimeEdit{{background:{C.SURFACE2};border:1px solid {C.BORDER};"
            f"border-radius:7px;padding:5px 6px;color:{C.TEXT};}}"
            f"QPushButton{{background:{C.SURFACE2};border:1px solid {C.BORDER};"
            f"border-radius:7px;padding:6px 14px;color:{C.TEXT};}}"
            f"QPushButton:hover{{background:{C.SURFACE3};}}"
        )

        form = QFormLayout(self)
        form.setContentsMargins(18, 16, 18, 14)
        form.setSpacing(9)

        self.title = QLineEdit(item.title if item else "")
        self.title.setPlaceholderText("一句话说清要交付什么")
        form.addRow("任务名称", self.title)

        self.content = QPlainTextEdit(item.content if item else "")
        self.content.setPlaceholderText("背景、范围、验收标准…先照抄原话也没关系")
        self.content.setFixedHeight(74)
        form.addRow("主要内容", self.content)

        project_row = QWidget()
        pr = QHBoxLayout(project_row)
        pr.setContentsMargins(0, 0, 0, 0)
        pr.setSpacing(8)
        self.project = QLineEdit(item.project if item else "")
        self.project.setPlaceholderText("项目名称")
        pr.addWidget(self.project, 2)
        self.oa_no = QLineEdit(item.oa_no if item else "")
        self.oa_no.setPlaceholderText("OA 号")
        pr.addWidget(self.oa_no, 1)
        form.addRow("项目 / OA", project_row)

        people_row = QWidget()
        pp = QHBoxLayout(people_row)
        pp.setContentsMargins(0, 0, 0, 0)
        pp.setSpacing(8)
        self.assigner = QLineEdit(item.assigner if item else "")
        self.assigner.setPlaceholderText("谁派给你的")
        pp.addWidget(self.assigner, 1)
        self.candidate = QLineEdit(item.candidate if item else "")
        self.candidate.setPlaceholderText("打算交给谁")
        pp.addWidget(self.candidate, 1)
        form.addRow("指派人 / 意向人", people_row)

        self.domain = QComboBox()
        for each in Domain:
            self.domain.addItem(each.label, str(each))
        current = item.domain if item else domain
        self.domain.setCurrentIndex(1 if current is Domain.LIFE else 0)
        form.addRow("归属", self.domain)

        self.moment = QDateTimeEdit()
        self.moment.setCalendarPopup(True)
        self.moment.setDisplayFormat("yyyy-MM-dd HH:mm")
        stamp = item.submitted_at if item else datetime.now()
        self.moment.setDateTime(QDateTime(stamp.year, stamp.month, stamp.day, stamp.hour, stamp.minute))
        form.addRow("提交时间", self.moment)

        note = QLabel("这里只记事实，先不判断象限和耗时 —— 那一步留给「排进日程」。")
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
            "content": self.content.toPlainText().strip(),
            "project": self.project.text().strip(),
            "oa_no": self.oa_no.text().strip(),
            "assigner": self.assigner.text().strip(),
            "candidate": self.candidate.text().strip(),
            "domain": Domain(self.domain.currentData()),
            "submitted_at": self.moment.dateTime().toPyDateTime(),
        }


class PoolPage(QWidget):
    """任务池列表 + 筛选。数据由主窗喂进来。"""

    new_requested = pyqtSignal()
    item_action = pyqtSignal(str, str)     # action, item_id
    filter_changed = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._status: PoolStatus | None = PoolStatus.WAITING
        self._keyword = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 12)
        root.setSpacing(10)

        # ---- 头部：筛选 + 搜索 + 新建 ----
        head = QHBoxLayout()
        head.setSpacing(7)

        self.filter_buttons: dict[str, QPushButton] = {}
        group = QFrame()
        group.setObjectName("SegGroup")
        group.setAttribute(Qt.WA_StyledBackground, True)
        gv = QHBoxLayout(group)
        gv.setContentsMargins(2, 2, 2, 2)
        gv.setSpacing(2)
        for key, text in [("waiting", "待安排"), ("planned", "已排期"), ("all", "全部")]:
            btn = QPushButton(text)
            btn.setObjectName("SegBtn")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setChecked(key == "waiting")
            btn.clicked.connect(lambda _, k=key: self._set_filter(k))
            gv.addWidget(btn)
            self.filter_buttons[key] = btn
        head.addWidget(group)

        self.search = QLineEdit()
        self.search.setObjectName("PoolSearch")
        self.search.setPlaceholderText("搜名称 / 项目 / OA 号 / 人…")
        self.search.textChanged.connect(self._on_search)
        head.addWidget(self.search, 1)

        add = QPushButton("记录一条")
        add.setObjectName("Primary")
        add.setCursor(Qt.PointingHandCursor)
        add.clicked.connect(self.new_requested)
        head.addWidget(add)
        root.addLayout(head)

        self.summary = QLabel("")
        self.summary.setObjectName("PoolSummary")
        root.addWidget(self.summary)

        # ---- 列表 ----
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        host = QWidget()
        self.list_layout = QVBoxLayout(host)
        self.list_layout.setContentsMargins(0, 0, 8, 0)
        self.list_layout.setSpacing(7)
        self.list_layout.addStretch(1)
        self.scroll.setWidget(host)
        root.addWidget(self.scroll, 1)

        self.empty = QLabel("")
        self.empty.setObjectName("PoolEmpty")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.hide()
        root.addWidget(self.empty)

    # ---------------- 筛选 ----------------
    def _set_filter(self, key: str) -> None:
        for name, btn in self.filter_buttons.items():
            btn.setChecked(name == key)
        self._status = None if key == "all" else PoolStatus(key)
        self.filter_changed.emit()

    def _on_search(self, text: str) -> None:
        self._keyword = text
        self.filter_changed.emit()

    @property
    def status_filter(self) -> PoolStatus | None:
        return self._status

    @property
    def keyword(self) -> str:
        return self._keyword.strip()

    # ---------------- 数据 ----------------
    def set_items(self, items: list[PoolItem], counts: dict[str, int], today: date) -> None:
        while self.list_layout.count() > 1:
            item = self.list_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

        for item in items:
            card = PoolCard(item, today)
            card.action.connect(self.item_action)
            self.list_layout.insertWidget(self.list_layout.count() - 1, card)

        waiting = counts.get("waiting", 0)
        oldest = counts.get("oldest_waiting_days", 0)
        bits = [f"待安排 {waiting}", f"已排期 {counts.get('planned', 0)}"]
        if counts.get("archived"):
            bits.append(f"归档 {counts.get('archived', 0)}")
        if oldest >= 3:
            bits.append(f"最久一条压了 {oldest} 天")
        self.summary.setText(" · ".join(bits))

        if items:
            self.empty.hide()
            self.scroll.show()
        else:
            self.scroll.hide()
            self.empty.setText(self._empty_text())
            self.empty.show()

    def _empty_text(self) -> str:
        if self.keyword:
            return f"没搜到「{self.keyword}」。换个词，或点「全部」看看已排期/已归档的。"
        if self._status is PoolStatus.WAITING:
            return "任务池是空的。\n接到还没想好怎么排的活，先按「记录一条」丢进来，别占用看板的格子。"
        if self._status is PoolStatus.PLANNED:
            return "还没有从池子里排出去的任务。"
        return "池子里还没有任何记录。"
