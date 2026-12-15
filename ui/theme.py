"""配色与样式表。界面只从这里取颜色，不散落硬编码。"""

from __future__ import annotations

from PyQt5.QtGui import QColor, QFont

from engine.domain.enums import Quadrant


def font(size: int, bold: bool = False, mono: bool = False) -> QFont:
    """统一用像素字号。QFont 的 pt 在高 DPI 下会被放大，和 QSS 的 px 对不上。"""
    face = QFont(MONO if mono else FONT)
    face.setPixelSize(size)
    face.setBold(bold)
    return face


def rgba(hex_color: str, alpha: float) -> str:
    """Qt 的 8 位 hex 是 #AARRGGBB，不是 #RRGGBBAA，所以必须显式转 rgba()。"""
    color = QColor(hex_color)
    return f"rgba({color.red()},{color.green()},{color.blue()},{alpha:.2f})"


class C:
    BG = "#0c0e12"
    SURFACE = "#15181e"
    SURFACE2 = "#1b1f27"
    SURFACE3 = "#232833"
    SURFACE4 = "#2b323d"
    BORDER = "#282e39"
    BORDER_SOFT = "#20252e"

    TEXT = "#e7ebf3"
    TEXT2 = "#b3bcca"
    DIM = "#8d97a8"
    MUTE = "#5b6474"

    Q1 = "#ff5f5f"
    Q2 = "#4d9cf5"
    Q3 = "#ffa63d"
    Q4 = "#6b7484"

    ACCENT = "#4d9cf5"
    OK = "#39d98a"
    WARN = "#ffb648"


QUADRANT_COLOR: dict[Quadrant, str] = {
    Quadrant.Q1: C.Q1,
    Quadrant.Q2: C.Q2,
    Quadrant.Q3: C.Q3,
    Quadrant.Q4: C.Q4,
}

FONT = "Microsoft YaHei UI"
MONO = "Consolas"

QSS = f"""
* {{
    font-family: "{FONT}";
    font-size: 13px;
    color: {C.TEXT};
    outline: none;
}}

QWidget#Root {{
    background: {C.SURFACE};
    border: 1px solid {C.BORDER};
}}

QFrame#TitleBar {{
    background: #12151a;
    border-bottom: 1px solid {C.BORDER_SOFT};
}}
QLabel#AppName {{
    font-size: 13px;
    font-weight: 600;
    letter-spacing: 0.3px;
}}
QLabel#AppTag {{
    color: {C.MUTE};
    font-size: 11px;
}}

QFrame#Sidebar {{
    background: #12151a;
    border-right: 1px solid {C.BORDER_SOFT};
}}
QPushButton#NavBtn {{
    background: transparent;
    border: none;
    border-radius: 10px;
    color: {C.MUTE};
    font-size: 16px;
    min-width: 38px;
    max-width: 38px;
    min-height: 38px;
    max-height: 38px;
}}
QPushButton#NavBtn:hover {{
    background: #1e232c;
    color: {C.TEXT2};
}}
QPushButton#NavBtn:checked {{
    background: #222936;
    color: #ffffff;
}}

QFrame#Toolbar {{
    background: {C.SURFACE};
    border-bottom: 1px solid {C.BORDER_SOFT};
}}
QLabel#PageTitle {{
    font-size: 15px;
    font-weight: 600;
}}
QLabel#PageSub {{
    color: {C.MUTE};
    font-size: 11px;
}}

QLabel#Chip {{
    background: {C.SURFACE3};
    border: 1px solid {C.BORDER_SOFT};
    border-radius: 10px;
    padding: 2px 9px;
    color: {C.DIM};
    font-size: 11px;
}}
QLabel#ChipQ2 {{
    background: #16202e;
    border: 1px solid #2c4361;
    border-radius: 10px;
    padding: 2px 9px;
    color: #9dc7f7;
    font-size: 11px;
}}

QPushButton {{
    background: {C.SURFACE2};
    border: 1px solid {C.BORDER};
    border-radius: 9px;
    padding: 6px 12px;
    color: {C.TEXT};
    font-size: 12px;
}}
QPushButton:hover {{
    background: {C.SURFACE3};
    border-color: #39414f;
}}
QPushButton#Primary {{
    background: {C.ACCENT};
    border: 1px solid #3b86dd;
    color: #ffffff;
    font-weight: 600;
}}
QPushButton#Primary:hover {{
    background: #5aa5f7;
}}
QPushButton#Ghost {{
    background: transparent;
    border: 1px solid {C.BORDER};
    color: {C.TEXT2};
}}
QPushButton#WinBtn {{
    background: transparent;
    border: none;
    border-radius: 7px;
    color: {C.DIM};
    font-size: 13px;
    min-width: 34px;
    max-width: 34px;
    min-height: 26px;
    max-height: 26px;
}}
QPushButton#WinBtn:hover {{
    background: #22272f;
    color: #ffffff;
}}
QPushButton#WinBtnClose:hover {{
    background: #e5484d;
    color: #ffffff;
}}
QPushButton#IconBtn {{
    background: rgba(255, 255, 255, 0.05);
    border: none;
    border-radius: 8px;
    color: {C.DIM};
    min-width: 28px;
    max-width: 28px;
    min-height: 28px;
    max-height: 28px;
}}
QPushButton#IconBtn:hover {{
    background: rgba(255, 255, 255, 0.12);
    color: #ffffff;
}}

QFrame#FocusBar {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #17202e, stop:1 #1a1d29);
    border: 1px solid #2c3a52;
    border-radius: 11px;
}}
QFrame#FocusBar[empty="true"] {{
    background: {C.SURFACE2};
    border: 1px solid {C.BORDER_SOFT};
}}
QLabel#FocusName {{
    font-size: 13px;
    font-weight: 600;
}}
QLabel#FocusMeta {{
    color: {C.DIM};
    font-size: 11px;
}}
QLabel#FocusTime {{
    font-family: "{MONO}";
    font-size: 18px;
    font-weight: 600;
}}

QFrame#QuadCard {{
    background: {C.SURFACE2};
    border: 1px solid {C.BORDER_SOFT};
    border-radius: 12px;
}}
QFrame#QuadHead {{
    background: transparent;
    border-bottom: 1px solid {C.BORDER_SOFT};
}}
QLabel#QuadName {{
    font-size: 12px;
    font-weight: 600;
}}

QWidget#TaskRow {{
    background: transparent;
    border-radius: 8px;
}}
QWidget#TaskRow:hover {{
    background: #232935;
}}
QWidget#TaskRow[running="true"] {{
    background: #1f2734;
}}
QLabel#TaskTitle {{
    font-size: 12px;
    color: #dfe4ee;
}}
QLabel#TaskTitle[running="true"] {{
    color: #ffffff;
    font-weight: 600;
}}
QLabel#TaskTitle[done="true"] {{
    color: {C.MUTE};
    text-decoration: line-through;
}}
QLabel#TaskMeta {{
    color: {C.MUTE};
    font-size: 10px;
}}
QLabel#AdhocTag {{
    background: #3a2a16;
    border: 1px solid #4a3620;
    border-radius: 4px;
    color: {C.WARN};
    font-size: 9px;
    padding: 0 4px;
}}

QPushButton#PlayBtn {{
    background: {C.SURFACE2};
    border: 1px solid #39414f;
    border-radius: 11px;
    color: {C.DIM};
    font-size: 12px;
    font-weight: 600;
    padding: 0;
    min-width: 22px;
    max-width: 22px;
    min-height: 22px;
    max-height: 22px;
}}
QPushButton#PlayBtn:hover {{
    background: {C.ACCENT};
    border-color: {C.ACCENT};
    color: #ffffff;
}}
QPushButton#PlayBtn[active="true"] {{
    background: {C.ACCENT};
    border-color: {C.ACCENT};
    color: #ffffff;
}}

QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollArea > QWidget > QWidget {{
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 7px;
    margin: 0;
}}
QScrollBar::handle:vertical {{
    background: #2c323d;
    border-radius: 3px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: #3a4250;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}

QLineEdit {{
    background: transparent;
    border: none;
    color: {C.TEXT};
    font-size: 12px;
    padding: 4px 2px;
}}
QLineEdit::placeholder {{
    color: {C.MUTE};
}}
QSpinBox {{
    background: {C.SURFACE3};
    border: 1px solid {C.BORDER_SOFT};
    border-radius: 6px;
    color: #cfd6e2;
    font-family: "{MONO}";
    font-size: 11px;
    padding: 2px 4px;
}}
QSpinBox::up-button, QSpinBox::down-button {{
    width: 0;
    border: none;
}}
QSpinBox::up-arrow, QSpinBox::down-arrow {{
    width: 0;
    height: 0;
}}

QFrame#AddBar {{
    background: #171b22;
    border-top: 1px solid {C.BORDER_SOFT};
}}
QFrame#GuideHint {{
    background: #151920;
    border-top: 1px solid {C.BORDER_SOFT};
}}
QLabel#GuideHintText {{
    color: #5f6a7c;
    font-size: 10px;
}}

QFrame#GuidePanel {{
    background: #1b2029;
    border-top: 1px solid {C.BORDER_SOFT};
}}
QLabel#GuideTitle {{
    font-size: 12px;
    font-weight: 600;
}}
QLabel#GuideAction {{
    font-size: 11px;
}}
QLabel#GuideItem {{
    color: {C.TEXT2};
    font-size: 10px;
}}
QLabel#GuideFoot {{
    color: {C.MUTE};
    font-size: 10px;
}}

QFrame#StatusBar {{
    background: #111419;
    border-top: 1px solid {C.BORDER_SOFT};
}}
QLabel#StatusText {{
    color: {C.MUTE};
    font-size: 10px;
}}
QLabel#StatusOk {{
    color: #6f8a78;
    font-size: 10px;
}}

QToolTip {{
    background: {C.SURFACE3};
    color: {C.TEXT};
    border: 1px solid {C.BORDER};
    border-radius: 6px;
    padding: 5px 8px;
    font-size: 11px;
}}

QCheckBox {{
    color: {C.TEXT2};
    font-size: 12px;
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #39414f;
    background: {C.SURFACE2};
}}
QCheckBox::indicator:checked {{
    background: {C.ACCENT};
    border-color: {C.ACCENT};
}}

QFrame#SettingRow {{
    border-bottom: 1px solid {C.BORDER_SOFT};
}}QLabel#SettingKey {{
    font-size: 12px;
}}
QLabel#SettingNote {{
    color: {C.MUTE};
    font-size: 10px;
}}
QLabel#PathBox {{
    background: #12151b;
    border: 1px solid {C.BORDER_SOFT};
    border-radius: 8px;
    color: #a9b4c6;
    font-family: "{MONO}";
    font-size: 11px;
    padding: 5px 9px;
}}

/* ---------- 日期导航 ---------- */
QPushButton#DateNav {{
    background: transparent;
    border: none;
    border-radius: 6px;
    color: {C.DIM};
    font-size: 11px;
    padding: 0;
    min-width: 20px;
    max-width: 20px;
    min-height: 20px;
    max-height: 20px;
}}
QPushButton#DateNav:hover {{
    background: {C.SURFACE3};
    color: #ffffff;
}}
QPushButton#DateNav:disabled {{
    color: #343b47;
}}
QPushButton#DateTitle {{
    background: transparent;
    border: none;
    padding: 0;
    text-align: left;
    font-size: 15px;
    font-weight: 600;
    color: {C.TEXT};
}}
QPushButton#DateTitle:hover {{
    color: #9dc7f7;
}}
QPushButton#TodayChip {{
    background: {C.SURFACE3};
    border: 1px solid {C.BORDER_SOFT};
    border-radius: 9px;
    color: {C.DIM};
    font-size: 10px;
    padding: 1px 7px;
    min-height: 18px;
    max-height: 18px;
}}
QPushButton#TodayChip:hover {{
    background: #2b3442;
    color: #ffffff;
}}

/* ---------- 未来 N 天速览 ---------- */
QFrame#WeekStrip {{
    background: {C.SURFACE};
    border-bottom: 1px solid {C.BORDER_SOFT};
}}
QFrame#DayChip {{
    background: {C.SURFACE2};
    border: 1px solid {C.BORDER_SOFT};
    border-radius: 9px;
}}
QFrame#DayChip:hover {{
    background: #232935;
    border-color: #39414f;
}}
QFrame#DayChip[selected="true"] {{
    background: #1b2637;
    border-color: #3b6b9e;
}}
QFrame#DayChip[kind="today"] {{
    border-color: #2f4056;
}}
QLabel#DayName {{
    font-size: 11px;
    color: {C.TEXT2};
}}
QLabel#DayChip[selected="true"] QLabel#DayName {{
    color: #cfe3fb;
    font-weight: 600;
}}
QLabel#DayMeta {{
    font-size: 9px;
    color: {C.MUTE};
}}
QLabel#DayMeta[busy="true"] {{
    color: #8fa9c6;
}}

/* ---------- 任务行上的计划时刻 ---------- */
QLabel#TimeBadge {{
    font-family: "{MONO}";
    font-size: 10px;
    color: #8fa0bb;
    background: #1c2530;
    border-radius: 4px;
    padding: 0 4px;
}}
QLabel#TimeBadge[due="true"] {{
    color: #ff9c9c;
    background: #351f22;
}}

/* ---------- 桌面与提醒页 ---------- */
QFrame#CardPanel {{
    background: {C.SURFACE2};
    border: 1px solid {C.BORDER_SOFT};
    border-radius: 12px;
}}
QLabel#CardTitle {{
    font-size: 13px;
    font-weight: 600;
}}
QLabel#CardSub {{
    color: {C.MUTE};
    font-size: 11px;
}}
QLabel#CardNote {{
    color: {C.DIM};
    font-size: 10px;
}}
QLabel#Tag {{
    background: #1c2634;
    border: 1px solid #2b3a4e;
    border-radius: 9px;
    padding: 1px 7px;
    color: #8ba7c7;
    font-size: 10px;
}}
QFrame#PreviewStage {{
    background: #0c0e12;
    border: 1px solid {C.BORDER_SOFT};
    border-radius: 10px;
}}

/* ---------- 日历弹窗 ---------- */
QCalendarWidget QWidget {{
    background: {C.SURFACE2};
    color: {C.TEXT};
}}
QCalendarWidget QAbstractItemView:enabled {{
    background: {C.SURFACE2};
    color: {C.TEXT2};
    selection-background-color: {C.ACCENT};
    selection-color: #ffffff;
    outline: none;
}}
QCalendarWidget QHeaderView::section {{
    background: {C.SURFACE2};
    color: {C.MUTE};
    border: none;
    border-bottom: 1px solid {C.BORDER_SOFT};
    padding: 3px 0;
    font-size: 10px;
}}
QCalendarWidget QToolButton {{
    background: transparent;
    border: none;
    color: {C.TEXT};
    padding: 3px 6px;
}}
QCalendarWidget QToolButton:hover {{
    background: {C.SURFACE3};
    border-radius: 6px;
}}
QCalendarWidget QMenu {{
    background: {C.SURFACE3};
    color: {C.TEXT};
}}
QCalendarWidget QSpinBox {{
    background: {C.SURFACE3};
    color: {C.TEXT};
}}

/* ---------- 分段切换（工作/生活、日周月年、任务池筛选） ---------- */
QFrame#SegGroup {{
    background: #12151b;
    border: 1px solid {C.BORDER_SOFT};
    border-radius: 9px;
}}
QPushButton#SegBtn {{
    background: transparent;
    border: none;
    border-radius: 7px;
    padding: 3px 10px;
    color: {C.DIM};
    font-size: 11px;
}}
QPushButton#SegBtn:hover {{
    color: {C.TEXT};
    background: #1d222b;
}}
QPushButton#SegBtn:checked {{
    background: #2b3442;
    color: #ffffff;
    font-weight: 600;
}}
QPushButton#SegBtn[tone="work"]:checked {{
    background: #22303f;
    color: #9dc7f7;
}}
QPushButton#SegBtn[tone="life"]:checked {{
    background: #1f2f26;
    color: #8fe0b0;
}}

/* 看板的 日/周/月/年 层级切换，比 SegBtn 更小一档 */
QPushButton#ScopeBtn {{
    background: transparent;
    border: none;
    border-radius: 5px;
    padding: 0 6px;
    color: {C.MUTE};
    font-size: 10px;
    min-height: 17px;
    max-height: 17px;
}}
QPushButton#ScopeBtn:hover {{
    color: {C.TEXT};
    background: #1d222b;
}}
QPushButton#ScopeBtn:checked {{
    background: #22303f;
    color: #9dc7f7;
    font-weight: 600;
}}

QLabel#AppVersion {{
    background: #161b22;
    border: 1px solid {C.BORDER_SOFT};
    border-radius: 4px;
    color: #4b5563;
    font-size: 10px;
    padding: 0 4px;
}}

QLabel#RangeTitle {{
    font-size: 13px;
    font-weight: 600;
    color: {C.TEXT};
}}

/* ---------- 任务池 ---------- */
QFrame#PoolCard {{
    background: {C.SURFACE2};
    border: 1px solid {C.BORDER_SOFT};
    border-radius: 10px;
}}
QFrame#PoolCard:hover {{
    border-color: #39414f;
    background: #1e232c;
}}
QLabel#PoolTitle {{
    font-size: 13px;
    font-weight: 600;
    color: {C.TEXT};
}}
QLabel#PoolContent {{
    color: {C.DIM};
    font-size: 11px;
}}
QLabel#PoolMeta {{
    color: {C.MUTE};
    font-size: 10px;
}}
QLabel#PoolStatus {{
    background: #20242c;
    border-radius: 4px;
    color: {C.MUTE};
    font-size: 10px;
    padding: 1px 5px;
}}
QLabel#PoolStatus[status="waiting"] {{
    background: #33260f;
    color: {C.WARN};
}}
QLabel#PoolStatus[status="planned"] {{
    background: #14261c;
    color: {C.OK};
}}
QLabel#PoolDomain {{
    background: #1b2b22;
    border-radius: 4px;
    color: #7fd6a2;
    font-size: 9px;
    padding: 0 4px;
}}
QPushButton#PoolPlanBtn {{
    background: transparent;
    border: 1px solid {C.BORDER};
    border-radius: 7px;
    color: {C.TEXT2};
    font-size: 11px;
    padding: 2px 9px;
}}
QPushButton#PoolPlanBtn:hover {{
    background: {C.ACCENT};
    border-color: {C.ACCENT};
    color: #ffffff;
}}
QLineEdit#PoolSearch {{
    background: #12151b;
    border: 1px solid {C.BORDER_SOFT};
    border-radius: 9px;
    color: {C.TEXT};
    font-size: 12px;
    padding: 5px 9px;
}}
QLabel#PoolSummary {{
    color: {C.MUTE};
    font-size: 11px;
}}
QLabel#PoolEmpty {{
    color: {C.MUTE};
    font-size: 12px;
    padding: 40px 20px;
}}
"""

# 弹窗里控件多、层级浅，单独给一张表；主窗与补录窗共用，免得两处各写一遍
DIALOG_QSS = (
    f"QDialog{{background:{C.SURFACE};}}"
    f"QLabel{{color:{C.TEXT2};font-size:12px;}}"
    f"QLineEdit{{background:{C.SURFACE2};border:1px solid {C.BORDER};"
    f"border-radius:7px;padding:6px 8px;color:{C.TEXT};}}"
    f"QComboBox{{background:{C.SURFACE2};border:1px solid {C.BORDER};"
    f"border-radius:7px;padding:5px 8px;color:{C.TEXT};}}"
    f"QComboBox QAbstractItemView{{background:{C.SURFACE3};color:{C.TEXT};"
    f"border:1px solid {C.BORDER};selection-background-color:{C.SURFACE4};}}"
    f"QSpinBox,QDateEdit,QTimeEdit{{background:{C.SURFACE2};border:1px solid {C.BORDER};"
    f"border-radius:7px;padding:5px 6px;color:{C.TEXT};}}"
    f"QSpinBox:disabled,QDateEdit:disabled,QTimeEdit:disabled{{color:{C.MUTE};"
    f"background:#12151b;border-color:{C.BORDER_SOFT};}}"
    f"QTimeEdit::up-button,QTimeEdit::down-button,QSpinBox::up-button,QSpinBox::down-button{{"
    f"width:14px;border:none;background:transparent;}}"
    f"QPushButton{{background:{C.SURFACE2};border:1px solid {C.BORDER};"
    f"border-radius:7px;padding:6px 14px;color:{C.TEXT};}}"
    f"QPushButton:hover{{background:{C.SURFACE3};}}"
    f"QPushButton:disabled{{color:{C.MUTE};border-color:{C.BORDER_SOFT};}}"
    f"QCheckBox{{color:{C.DIM};font-size:11px;}}"
    f"QScrollArea{{background:transparent;border:none;}}"
)

# 补录窗里的记录行
QSS += f"""
QFrame#LogRow {{
    background: {C.SURFACE2};
    border: 1px solid {C.BORDER_SOFT};
    border-radius: 8px;
}}
QFrame#LogRow[manual="true"] {{
    border-color: #33405a;
}}
QLabel#LogWhen {{
    color: {C.TEXT};
    font-size: 12px;
}}
QLabel#LogSpan {{
    color: {C.DIM};
    font-size: 11px;
}}
QLabel#LogTag {{
    color: {C.MUTE};
    font-size: 10px;
    border: 1px solid {C.BORDER};
    border-radius: 6px;
    padding: 1px 6px;
}}
QPushButton#LogBtn {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    color: {C.DIM};
    font-size: 11px;
    padding: 2px 7px;
}}
QPushButton#LogBtn:hover {{
    background: {C.SURFACE4};
    color: #ffffff;
}}
QLabel#LogEmpty {{
    color: {C.MUTE};
    font-size: 11px;
    padding: 22px 8px;
}}
QLabel#LogTotal {{
    color: {C.DIM};
    font-size: 11px;
}}
"""
