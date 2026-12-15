"""引擎门面 —— 界面唯一需要认识的类。

等价于 CAE 里的求解器输入卡：界面把意图翻译成这里的调用，
不关心引擎内部用了什么存储、怎么算的。
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from .domain.enums import Domain, PoolStatus, Quadrant, TaskSource, TaskStatus
from .domain.guide import GUIDES, QuadrantGuide
from .domain.models import (
    DayStats,
    PoolItem,
    Reminder,
    Session,
    Task,
    TimeLogEntry,
    TimerState,
)
from .domain.period import Period, PeriodRange, range_of
from .events import REPORT_UPDATED, EventBus
from .ports.clock import Clock, SystemClock
from .ports.repository import Repository
from .services.pool_service import PoolError, PoolService
from .services.reminder_service import ReminderService
from .services.report_service import ReportService
from .services.stats_service import StatsService
from .services.task_service import TaskError, TaskService
from .services.timer_service import STALE_HEARTBEAT, TimerError, TimerService
from .services.timelog_service import TimeLogError, TimeLogService

__all__ = [
    "Engine",
    "EngineError",
    "TaskError",
    "TimerError",
    "TimeLogError",
    "PoolError",
    "Quadrant",
    "Domain",
    "PoolStatus",
    "Period",
    "PeriodRange",
    "TaskSource",
    "TaskStatus",
    "Task",
    "PoolItem",
    "Session",
    "DayStats",
    "TimerState",
    "TimeLogEntry",
    "Reminder",
    "QuadrantGuide",
]


class EngineError(RuntimeError):
    pass


class Engine:
    def __init__(
        self,
        repo: Repository,
        clock: Clock | None = None,
        stale_timeout: timedelta | None = None,
        report_dir: Path | None = None,
    ) -> None:
        self._repo = repo
        self._clock = clock or SystemClock()
        self._events = EventBus()
        self._tasks = TaskService(repo, self._clock, self._events)
        self._timer = TimerService(
            repo, self._clock, self._events, stale_timeout or STALE_HEARTBEAT
        )
        self._stats = StatsService(repo, self._clock)
        self._report = ReportService(report_dir, repo, self._stats) if report_dir else None
        self._reminders = ReminderService(self._clock, self._timer, self._tasks)
        self._pool = PoolService(repo, self._clock, self._events, self._tasks)
        self._timelog = TimeLogService(repo, self._clock, self._events)
        self._domain: Domain | None = None
        self._timer.restore()
        self._reminders.arm()

    # ---------------- 元信息 ----------------
    @property
    def clock(self) -> Clock:
        return self._clock

    def now(self):
        return self._clock.now()

    def subscribe(self, handler) -> None:
        self._events.subscribe(handler)

    def guides(self) -> tuple[QuadrantGuide, ...]:
        return GUIDES

    # ---------------- 领域（工作 / 生活） ----------------
    @property
    def active_domain(self) -> Domain | None:
        """当前聚焦的领域。None = 不分领域看全部。"""
        return self._domain

    def set_active_domain(self, domain: Domain | str | None) -> None:
        """切换领域。看板、统计、提醒的"下一个"都跟着这条设定走。"""
        self._domain = None if domain is None else Domain.parse(domain)
        self._reminders.set_domain(self._domain)

    # ---------------- 任务 ----------------
    def list_tasks(
        self,
        day: date | None = None,
        domain: Domain | None = None,
        scope: Period | str = Period.DAY,
    ) -> list[Task]:
        return self._tasks.list(day, domain, scope)

    def tasks_by_quadrant(
        self,
        day: date | None = None,
        domain: Domain | None = None,
        scope: Period | str = Period.DAY,
    ) -> dict[Quadrant, list[Task]]:
        return self._tasks.by_quadrant(day, domain, scope)

    def add_task(
        self,
        title: str,
        quadrant: Quadrant,
        minutes: int | None = None,
        adhoc: bool = False,
        day: date | None = None,
        start_time=None,
        domain: Domain | None = None,
        scope: Period | str | None = None,
    ) -> Task:
        return self._tasks.add(
            title,
            quadrant,
            minutes,
            TaskSource.ADHOC if adhoc else TaskSource.PLANNED,
            day,
            start_time,
            domain or self._domain or Domain.WORK,
            scope or Period.DAY,
        )

    def plan_summary(
        self,
        period: Period | str,
        anchor: date,
        domain: Domain | None = None,
    ) -> dict:
        """周期视图的一屏数字：这一层规划几条、下面的日任务排了多少。"""
        return self._tasks.plan_summary(period, anchor, domain)

    def plan_to_day(
        self,
        task_id: str,
        day: date,
        minutes: int | None = None,
        start_time=None,
        title: str | None = None,
    ) -> Task:
        """把周/月/年规划落到具体某天，变成可计时的日任务。"""
        return self._tasks.drop_to_day(task_id, day, minutes, start_time, title)

    def reschedule(self, task_id: str, day: date | None, start_time=None) -> Task:
        """改排期：挪到别的日子、或指定几点开始。"""
        return self._tasks.reschedule(task_id, day, start_time)

    def carry_over(self, task_id: str) -> Task:
        """没做完的任务顺延到今天。"""
        return self._tasks.carry_over(task_id)

    def week_overview(
        self, start: date | None = None, days: int = 7, domain: Domain | None = None
    ) -> list[dict]:
        return self._tasks.overview(start or self._clock.now().date(), days, domain)

    def task_counts(
        self, start: date, end: date, domain: Domain | None = None
    ) -> dict[date, int]:
        return self._tasks.counts(start, end, domain)

    def update_task(self, task_id: str, **fields) -> Task:
        return self._tasks.update(task_id, **fields)

    def get_task(self, task_id: str) -> Task | None:
        return self._repo.get_task(task_id)

    def move_task(self, task_id: str, quadrant: Quadrant, sort_order: float | None = None) -> Task:
        return self._tasks.move(task_id, quadrant, sort_order)

    def complete_task(self, task_id: str) -> Task:
        if self._timer.current_task_id == task_id:
            self._timer.stop(completed=True)
        return self._tasks.complete(task_id)

    def drop_task(self, task_id: str) -> Task:
        if self._timer.current_task_id == task_id:
            self._timer.stop(completed=False)
        return self._tasks.drop(task_id)

    def reopen_task(self, task_id: str) -> Task:
        return self._tasks.reopen(task_id)

    def delete_task(self, task_id: str) -> None:
        if self._timer.current_task_id == task_id:
            self._timer.stop(completed=False)
        self._tasks.delete(task_id)

    def next_task(
        self,
        exclude: set[str] | None = None,
        day: date | None = None,
        domain: Domain | None = None,
    ) -> Task | None:
        return self._tasks.next_task(day, exclude, domain)

    # ---------------- 计时 ----------------
    def start(self, task_id: str) -> TimerState:
        return self._timer.start(task_id)

    def pause(self) -> TimerState | None:
        return self._timer.pause()

    def resume(self) -> TimerState | None:
        return self._timer.resume()

    def stop(self, completed: bool = True) -> Session | None:
        return self._timer.stop(completed=completed)

    def timer_state(self) -> TimerState | None:
        return self._timer.state()

    def heartbeat(self) -> None:
        self._timer.heartbeat()

    # ---------------- 补录 / 校正工时 ----------------
    def timelog_entries(self, task_id: str, day: date | None = None) -> list[TimeLogEntry]:
        return self._timelog.entries(task_id, day)

    def timelog_day_seconds(self, task_id: str, day: date) -> int:
        """该任务这天到底投了多少。补录后拿它跟看板上的"已用"对得上。"""
        return self._timelog.day_seconds(task_id, day)

    def timelog_add(self, task_id: str, day: date, start, minutes: int) -> TimeLogEntry:
        """补一笔：从 start 开始做了 minutes 分钟。忘记开计时就走这里。"""
        return self._timelog.add(task_id, day, start, minutes)

    def timelog_update(self, session_id: str, day: date, start, minutes: int) -> TimeLogEntry:
        """校正一条已有记录（自动计时的也能改，改完标记为手工）。"""
        return self._timelog.update(session_id, day, start, minutes)

    def timelog_delete(self, session_id: str) -> None:
        self._timelog.delete(session_id)

    def timelog_set_day_total(self, task_id: str, day: date, minutes: int) -> int:
        """把这天这条任务的总额直接定成 minutes，返回实际落下的分钟数。"""
        return self._timelog.set_day_total(task_id, day, minutes)

    # ---------------- 提醒 ----------------
    def poll_reminder(self) -> Reminder | None:
        reminder = self._reminders.poll()
        if reminder is not None:
            self._events.publish("reminder.fired", reminder)
        return reminder

    def set_reminder_interval(self, minutes: int) -> None:
        self._reminders.set_interval(minutes)

    @property
    def reminder_interval(self) -> int:
        return self._reminders.interval_minutes

    @property
    def reminder_display(self) -> int:
        return self._reminders.display_seconds

    def set_reminder_display(self, seconds: int) -> None:
        self._reminders.set_display_seconds(seconds)

    def set_reminders_enabled(self, value: bool) -> None:
        self._reminders.set_enabled(bool(value))

    @property
    def reminders_enabled(self) -> bool:
        return self._reminders.enabled

    def snooze_reminder(self, minutes: int = 5) -> None:
        self._reminders.snooze(minutes)

    def next_reminder_at(self):
        return self._reminders.next_due_at()

    # ---------------- 统计 ----------------
    def daily_stats(self, day: date | None = None, domain: Domain | None = None) -> DayStats:
        return self._stats.daily(day, domain=domain)

    def month_stats(self, year: int, month: int, domain: Domain | None = None) -> DayStats:
        return self._stats.month_total(year, month, domain=domain)

    def period_range(self, period: Period | str, anchor: date) -> PeriodRange:
        return range_of(period, anchor)

    def period_stats(
        self, period: Period | str, anchor: date, domain: Domain | None = None
    ) -> DayStats:
        return self._stats.period_total(period, anchor, domain=domain)

    def period_breakdown(
        self, period: Period | str, anchor: date, domain: Domain | None = None
    ) -> list[dict]:
        span = range_of(period, anchor)
        return self._stats.range_breakdown(span.start, span.end, domain=domain)

    def task_breakdown(
        self, day: date | None = None, domain: Domain | None = None
    ) -> list[dict]:
        return self._stats.task_breakdown(day, domain=domain)

    # ---------------- 任务池 ----------------
    def pool_add(self, title: str, **fields) -> PoolItem:
        return self._pool.add(title, **fields)

    def pool_update(self, item_id: str, **fields) -> PoolItem:
        return self._pool.update(item_id, **fields)

    def pool_list(
        self,
        status: PoolStatus | str | None = None,
        domain: Domain | None = None,
        keyword: str = "",
    ) -> list[PoolItem]:
        return self._pool.list(status, domain, keyword)

    def pool_counts(self, domain: Domain | None = None) -> dict[str, int]:
        return self._pool.counts(domain)

    def pool_get(self, item_id: str) -> PoolItem | None:
        return self._pool.get(item_id)

    def pool_archive(self, item_id: str) -> PoolItem:
        return self._pool.archive(item_id)

    def pool_reopen(self, item_id: str) -> PoolItem:
        return self._pool.reopen(item_id)

    def pool_delete(self, item_id: str) -> None:
        self._pool.delete(item_id)

    def pool_plan(
        self,
        item_id: str,
        quadrant: Quadrant,
        day: date | None = None,
        minutes: int | None = None,
        start_time=None,
        title: str | None = None,
    ) -> Task:
        """把池里的一条排进四象限。界面「排进日程」走这里。"""
        return self._pool.plan_into(
            item_id, quadrant, day=day, minutes=minutes, start_time=start_time, title=title
        )

    def task_actual_seconds(self, task_id: str) -> int:
        now = self._clock.now()
        total = sum(
            (s.duration(now).total_seconds() for s in self._repo.sessions_for_task(task_id)),
            0.0,
        )
        return int(total)

    def update_report(self, day: date | None = None) -> Path | None:
        """重写当月 md 台账。未配置报告目录时返回 None。"""
        if self._report is None:
            return None
        path = self._report.update(day or self._clock.now().date())
        self._events.publish(REPORT_UPDATED, path)
        return path

    def day_snapshot(self, day: date | None = None, domain: Domain | None = None) -> dict:
        """界面刷新一次要的全部数据，减少往返。"""
        target = day or self._clock.now().date()
        return {
            "day": target,
            "domain": domain,
            "tasks": self.list_tasks(target, domain),
            "timer": self.timer_state(),
            "stats": self.daily_stats(target, domain),
            "next_reminder_at": self.next_reminder_at(),
            "guides": self.guides(),
        }
