"""统计周期：日 / 周 / 月 / 年。

只解决两个问题：给定锚点日期，这个周期的闭区间是哪两天；往前/往后翻一页落在哪天。
放在领域层是为了让界面和引擎对"这一周到底是哪七天"只有一个答案。
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum


class Period(StrEnum):
    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    YEAR = "year"

    @property
    def label(self) -> str:
        return {
            Period.DAY: "日",
            Period.WEEK: "周",
            Period.MONTH: "月",
            Period.YEAR: "年",
        }[self]

    @property
    def word(self) -> str:
        """「本周」里的那个「周」。"""
        return {
            Period.DAY: "日",
            Period.WEEK: "周",
            Period.MONTH: "月",
            Period.YEAR: "年",
        }[self]

    @classmethod
    def parse(cls, value: object) -> Period:
        if isinstance(value, Period):
            return value
        try:
            return cls(str(value))
        except ValueError as error:
            raise ValueError(f"未知统计周期: {value}") from error


def shift_anchor(period: Period, anchor: date, step: int) -> date:
    """往前后各翻 step 个周期。月/年按日历翻，不会因为 31 号而漂移。"""
    if period is Period.DAY:
        return anchor + timedelta(days=step)
    if period is Period.WEEK:
        return anchor + timedelta(days=7 * step)
    if period is Period.MONTH:
        months = anchor.year * 12 + (anchor.month - 1) + step
        year, month = divmod(months, 12)
        return date(year, month + 1, 1)
    return date(anchor.year + step, 1, 1)


@dataclass(frozen=True)
class PeriodRange:
    period: Period
    start: date
    end: date
    anchor: date

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1

    def contains(self, day: date) -> bool:
        return self.start <= day <= self.end

    @property
    def label(self) -> str:
        start, end = self.start, self.end
        if self.period is Period.DAY:
            return f"{start.year} 年 {start.month} 月 {start.day} 日"
        if self.period is Period.WEEK:
            left = f"{start.month} 月 {start.day} 日"
            right = f"{end.month} 月 {end.day} 日"
            if start.year != end.year:
                return f"{start.year} 年 {left} – {end.year} 年 {right}"
            if start.year != self.anchor.year:
                return f"{start.year} 年 {left} – {right}"
            return f"{left} – {right}"
        if self.period is Period.MONTH:
            return f"{start.year} 年 {start.month} 月"
        return f"{start.year} 年"

    def caption(self, today: date | None = None) -> str:
        """环形图中间那行字：落在今天就说「今/本」，否则说「该」。"""
        now = bool(today and self.contains(today))
        if self.period is Period.DAY:
            return "今日投入" if now else "当日投入"
        prefix = "本" if now else "该"
        return {
            Period.WEEK: f"{prefix}周投入",
            Period.MONTH: f"{prefix}月投入",
            Period.YEAR: f"{prefix}年投入",
        }[self.period]


def range_of(period: Period | str, anchor: date) -> PeriodRange:
    """锚点 → 闭区间。周从周一开始，月按自然月，年按自然年。"""
    period = Period.parse(period)
    if period is Period.DAY:
        return PeriodRange(period, anchor, anchor, anchor)
    if period is Period.WEEK:
        start = anchor - timedelta(days=anchor.weekday())
        return PeriodRange(period, start, start + timedelta(days=6), anchor)
    if period is Period.MONTH:
        last = calendar.monthrange(anchor.year, anchor.month)[1]
        return PeriodRange(
            period, date(anchor.year, anchor.month, 1), date(anchor.year, anchor.month, last), anchor
        )
    return PeriodRange(period, date(anchor.year, 1, 1), date(anchor.year, 12, 31), anchor)
