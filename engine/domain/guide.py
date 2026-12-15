"""四象限引导文案。

集中管理，界面不硬编码任何一条文案。改措辞只改这里。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .enums import Quadrant


@dataclass(frozen=True)
class QuadrantGuide:
    quadrant: Quadrant
    metaphor: str          # 碎石类事物
    hint: str              # 卡头一行短提示
    action: str            # 行动建议
    items: tuple[str, ...]  # 典型事项
    example: str           # 输入框上方的示例
    target_low: float      # 建议占比下限（百分数）
    target_high: float     # 建议占比上限（百分数）
    footnote: str = ""     # 浮层角落的一句话

    @property
    def target_text(self) -> str:
        low, high = self.target_low, self.target_high
        if high <= 0:
            return "0%"
        if high <= 1:
            return "不超过 1%"
        if low >= high:
            return f"{_num(low)}% 左右"
        return f"{_num(low)}–{_num(high)}%"

    @property
    def target_mid(self) -> float:
        return (self.target_low + self.target_high) / 2


def _num(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:g}"


GUIDES: tuple[QuadrantGuide, ...] = (
    QuadrantGuide(
        quadrant=Quadrant.Q1,
        metaphor="碎石类事物",
        hint="碎石类 · 不得不做",
        action="不得不做",
        items=("紧急状况", "迫切的问题", "限期完成的会议或工作"),
        example="限期完成的会议或工作",
        target_low=20,
        target_high=25,
        footnote="先罗盘，后时钟",
    ),
    QuadrantGuide(
        quadrant=Quadrant.Q2,
        metaphor="鹅卵石类事物",
        hint="鹅卵石类 · 有计划地安排",
        action="有计划地安排时间去做",
        items=("准备工作", "预防措施", "计划", "人际关系的建立", "提高自己的能力"),
        example="准备工作、预防措施、计划",
        target_low=65,
        target_high=80,
        footnote="这块决定你的上限",
    ),
    QuadrantGuide(
        quadrant=Quadrant.Q3,
        metaphor="细沙类事物",
        hint="细沙类 · 授权或抽空",
        action="授权给别人做，或者抽空做",
        items=("造成干扰的事情、电话", "某些信件、文件、报告", "某些会议的出席", "一些迫在眉睫的事情"),
        example="造成干扰的电话、某些会议出席",
        target_low=12,
        target_high=18,
        footnote="别人的紧急≠你的重要",
    ),
    QuadrantGuide(
        quadrant=Quadrant.Q4,
        metaphor="水类事物",
        hint="水类 · 可以不做",
        action="可以不做",
        items=("忙碌、琐碎的事情", "广告函件", "纯粹浪费时间的事情", "有趣无益的活动"),
        example="刷广告、琐碎杂事、无益活动",
        target_low=0,
        target_high=1,
        footnote="做了也不会记得",
    ),
)

GUIDE_BY_QUADRANT: dict[Quadrant, QuadrantGuide] = {g.quadrant: g for g in GUIDES}


def guide_for(q: Quadrant) -> QuadrantGuide:
    return GUIDE_BY_QUADRANT[q]
