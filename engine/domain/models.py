"""领域模型。纯数据 + 少量派生属性，不含业务编排。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from uuid import uuid4

from .enums import Domain, PoolStatus, Quadrant, TaskSource, TaskStatus
from .period import Period


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


@dataclass
class Task:
    """一条任务，或一条周期规划。

    scope 决定它是哪一层的东西：
    - DAY   执行层。day 就是那天，可计时、进统计、进提醒。
    - WEEK/MONTH/YEAR  规划层。day 存该周期的第一天（周一 / 1 号 / 1 月 1 日），
      只表示"属于哪一周/月/年"，不计时、不进统计。写着"月底完成标书"的那条，
      不该因为你在周五做了两小时就算成周五的活。
    """

    title: str
    quadrant: Quadrant
    id: str = field(default_factory=lambda: new_id("t"))
    estimated_minutes: int | None = None
    status: TaskStatus = TaskStatus.PENDING
    source: TaskSource = TaskSource.PLANNED
    created_at: datetime = field(default_factory=datetime.now)
    completed_at: datetime | None = None
    sort_order: float = 0.0
    note: str = ""
    day: date = field(default_factory=date.today)
    # 计划开始时刻。None 表示"这一天里随时做"，不参与时刻排序与到点判断。
    start_time: time | None = None
    # 工作 / 生活。看板与统计都按它分屏。
    domain: Domain = Domain.WORK
    # 规划层级。日=执行，周/月/年=规划。
    scope: Period = Period.DAY
    # 规划落到具体某天时生成的日任务，回写在这里，方便回查"这条规划排出去没有"。
    planned_task_id: str | None = None
    planned_day: date | None = None

    @property
    def is_plan(self) -> bool:
        """周/月/年层级的规划条目：只做计划，不计时。"""
        return self.scope is not Period.DAY

    @property
    def is_open(self) -> bool:
        return self.status.is_open

    @property
    def is_adhoc(self) -> bool:
        return self.source is TaskSource.ADHOC

    @property
    def estimated_seconds(self) -> int | None:
        return None if self.estimated_minutes is None else self.estimated_minutes * 60

    @property
    def scheduled_at(self) -> datetime | None:
        """计划开工的完整时刻。没设时刻的任务返回 None。"""
        if self.start_time is None:
            return None
        return datetime.combine(self.day, self.start_time)

    @property
    def has_schedule(self) -> bool:
        return self.start_time is not None

    def due_minutes(self, now: datetime) -> int | None:
        """已到点多久（分钟）。未到点、已完成、未设时刻都返回 None。"""
        at = self.scheduled_at
        if at is None or not self.status.is_open or now < at:
            return None
        return int((now - at).total_seconds() // 60)


@dataclass
class Session:
    """一次连续投入的时间区间。

    统计的唯一真值来源：实际耗时 = Σ(Session 时长)。
    暂停后继续会新开一个 Session，因此每个 Session 都是纯区间，没有"扣暂停"的复杂度。

    is_manual 表示这条是"事后补录/被人改过"，不是计时器原样跑出来的。
    统计一视同仁，标记只是为了让复盘时能分清哪些时间是回忆出来的。
    """

    task_id: str
    title_snapshot: str
    quadrant_snapshot: Quadrant
    started_at: datetime
    id: str = field(default_factory=lambda: new_id("s"))
    ended_at: datetime | None = None
    planned_minutes: int | None = None
    heartbeat_at: datetime | None = None
    domain_snapshot: Domain = Domain.WORK
    is_manual: bool = False

    @property
    def is_open(self) -> bool:
        return self.ended_at is None

    def duration(self, now: datetime | None = None) -> timedelta:
        end = self.ended_at or (now or datetime.now())
        if end <= self.started_at:
            return timedelta(0)
        return end - self.started_at


@dataclass(frozen=True)
class TimerState:
    """给界面渲染的计时视图。界面拿它本地插值，不需要引擎每秒推送。"""

    task_id: str
    title: str
    quadrant: Quadrant
    started_at: datetime
    as_of: datetime          # 快照时刻。界面用 elapsed + (now - as_of) 本地插值
    elapsed_seconds: int
    planned_minutes: int | None = None
    is_paused: bool = False
    domain: Domain = Domain.WORK

    @property
    def remaining_seconds(self) -> int | None:
        if self.planned_minutes is None:
            return None
        return self.planned_minutes * 60 - self.elapsed_seconds

    @property
    def is_overdue(self) -> bool:
        remaining = self.remaining_seconds
        return remaining is not None and remaining < 0


@dataclass(frozen=True)
class TimeLogEntry:
    """一条工时记录，给"补录 / 校正"界面渲染用。

    和 Session 的区别只有一点：时长已经算好、正在跑的那条也标出来了，
    界面不需要再拿 now 去减。
    """

    session_id: str
    started_at: datetime
    ended_at: datetime | None
    seconds: int
    is_manual: bool = False

    @property
    def is_running(self) -> bool:
        return self.ended_at is None

    @property
    def day(self) -> date:
        return self.started_at.date()


@dataclass(frozen=True)
class Reminder:
    """右下角提醒卡的内容。kind=current 表示当前任务，kind=next 表示下一个任务。"""

    kind: str
    title: str
    quadrant: Quadrant
    fired_at: datetime
    task_id: str | None = None
    remaining_seconds: int | None = None
    planned_minutes: int | None = None
    elapsed_seconds: int | None = None

    @property
    def is_current(self) -> bool:
        return self.kind == "current"


@dataclass(frozen=True)
class QuadrantStat:
    quadrant: Quadrant
    seconds: int
    ratio: float          # 实际占比，百分数
    target_low: float
    target_high: float

    @property
    def deviation(self) -> float:
        """实际占比 − 建议区间中值。正=超支，负=不足。"""
        return self.ratio - (self.target_low + self.target_high) / 2

    @property
    def in_target(self) -> bool:
        return self.target_low <= self.ratio <= self.target_high


@dataclass
class DayStats:
    day: date
    total_seconds: int = 0
    estimated_seconds: int = 0
    quadrants: list[QuadrantStat] = field(default_factory=list)
    task_total: int = 0
    task_done: int = 0
    task_dropped: int = 0
    adhoc_seconds: int = 0
    session_count: int = 0

    @property
    def completion_rate(self) -> float:
        """放弃的任务不进分母，否则"及时止损"反而拉低分数。"""
        denom = self.task_total - self.task_dropped
        if denom <= 0:
            return 0.0
        return self.task_done / denom * 100

    @property
    def adhoc_ratio(self) -> float:
        if not self.total_seconds:
            return 0.0
        return self.adhoc_seconds / self.total_seconds * 100

    @property
    def estimate_deviation(self) -> float | None:
        """实际 vs 预估的偏差百分比，只统计两边都有值的口径。"""
        if not self.estimated_seconds:
            return None
        return (self.total_seconds - self.estimated_seconds) / self.estimated_seconds * 100


@dataclass
class PoolItem:
    """任务池里的一条：收到了，但还没想好怎么排。

    和 Task 的区别是它没有象限、没有耗时 —— 正因为还没判断。等判断清楚了，
    用 plan_into 转成当天的任务；两条记录通过 planned_task_id 串起来，能回查。
    """

    title: str
    content: str = ""
    submitted_at: datetime = field(default_factory=datetime.now)
    project: str = ""        # 项目名称
    oa_no: str = ""          # OA 单号
    assigner: str = ""       # 指派人：谁给你的
    candidate: str = ""      # 意向人：你打算交给谁 / 谁合适
    domain: Domain = Domain.WORK
    status: PoolStatus = PoolStatus.WAITING
    id: str = field(default_factory=lambda: new_id("p"))
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)
    planned_task_id: str | None = None
    planned_day: date | None = None
    note: str = ""

    @property
    def is_waiting(self) -> bool:
        return self.status is PoolStatus.WAITING

    @property
    def project_text(self) -> str:
        """项目和 OA 号合成一行，缺哪个都不留空括号。"""
        if self.project and self.oa_no:
            return f"{self.project} · {self.oa_no}"
        return self.project or self.oa_no

    def waiting_days(self, today: date) -> int:
        """在池子里躺了几天。已经排掉/归档的不算。"""
        if self.status is not PoolStatus.WAITING:
            return 0
        return max(0, (today - self.submitted_at.date()).days)
