"""提醒调度。

只回答一个问题："现在该不该弹、弹什么"。渲染交给界面。
判定是纯函数式的：给定 now，返回 Reminder 或 None，测试可以随便快进时间。
"""

from __future__ import annotations

from datetime import datetime, timedelta

from ..domain.enums import Domain
from ..domain.models import Reminder, TimerState
from ..ports.clock import Clock
from .task_service import TaskService
from .timer_service import TimerService

DEFAULT_INTERVAL_MINUTES = 15
DEFAULT_DISPLAY_SECONDS = 30


class ReminderService:
    def __init__(
        self,
        clock: Clock,
        timer: TimerService,
        tasks: TaskService,
        interval_minutes: int = DEFAULT_INTERVAL_MINUTES,
    ) -> None:
        self._clock = clock
        self._timer = timer
        self._tasks = tasks
        self._interval_minutes = interval_minutes
        self._display_seconds = DEFAULT_DISPLAY_SECONDS
        self._last_fired: datetime | None = None
        self._enabled = True
        # 推「下一个」时只看当前领域：晚上切到生活，就别再拿公司的事催人
        self._domain: Domain | None = None

    def set_domain(self, domain: Domain | None) -> None:
        self._domain = domain

    # ---------------- 配置 ----------------
    @property
    def interval_minutes(self) -> int:
        return self._interval_minutes

    def set_interval(self, minutes: int) -> None:
        """改间隔的时候从现在重新起算。

        不这么做的话，把「每 60 分钟」改成「每 5 分钟」，会因为上一次弹是 20 分钟前、
        新间隔已经"过期"，改完立刻就弹 —— 看起来就像程序在乱弹。
        """
        if minutes <= 0:
            raise ValueError("提醒间隔必须大于 0 分钟")
        if minutes == self._interval_minutes:
            return
        self._interval_minutes = minutes
        self._last_fired = self._clock.now()

    @property
    def display_seconds(self) -> int:
        return self._display_seconds

    def set_display_seconds(self, seconds: int) -> None:
        if seconds <= 0:
            raise ValueError("展示时长必须大于 0 秒")
        self._display_seconds = seconds

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, value: bool) -> None:
        """重新打开时从这一刻起算，别一开就补一发。"""
        changed = value != self._enabled
        self._enabled = value
        if changed and value:
            self._last_fired = self._clock.now()

    # ---------------- 调度 ----------------
    def arm(self, now: datetime | None = None) -> None:
        """引擎启动时调用。不 arm 的话第一张卡会立刻弹出来，很烦。"""
        self._last_fired = now or self._clock.now()

    def next_due_at(self) -> datetime | None:
        if self._last_fired is None or not self._enabled:
            return None
        return self._last_fired + timedelta(minutes=self._interval_minutes)

    def snooze(self, minutes: int = 5) -> None:
        self._last_fired = self._clock.now() + timedelta(minutes=minutes) - timedelta(
            minutes=self._interval_minutes
        )

    def poll(self, now: datetime | None = None) -> Reminder | None:
        moment = now or self._clock.now()
        if not self._enabled:
            return None
        if self._last_fired is None:
            self.arm(moment)
            return None
        if moment < self._last_fired:
            # 系统时间被往回拨（对时、改时区）：重新起算，不要让差值变成负数后猛弹
            self._last_fired = moment
            return None
        if moment - self._last_fired < timedelta(minutes=self._interval_minutes):
            return None

        state = self._timer.state()
        reminder = self._build(state, moment)
        self._last_fired = moment
        return reminder

    # ---------------- 内部 ----------------
    def _build(self, state: TimerState | None, moment: datetime) -> Reminder | None:
        if state is not None:
            return Reminder(
                kind="current",
                title=state.title,
                quadrant=state.quadrant,
                fired_at=moment,
                task_id=state.task_id,
                remaining_seconds=state.remaining_seconds,
                planned_minutes=state.planned_minutes,
                elapsed_seconds=state.elapsed_seconds,
            )

        candidate = self._tasks.next_task(moment.date(), domain=self._domain)
        if candidate is None:
            return None

        return Reminder(
            kind="next",
            title=candidate.title,
            quadrant=candidate.quadrant,
            fired_at=moment,
            task_id=candidate.id,
            remaining_seconds=candidate.estimated_seconds,
            planned_minutes=candidate.estimated_minutes,
        )
