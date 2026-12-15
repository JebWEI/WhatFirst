"""计时状态机。

规则：
- 同一时刻只有一个任务在计时；开始新任务自动结算上一个（不弹窗打断）。
- 暂停 = 结算当前区间；继续 = 新开一个区间。所以每个 Session 都是纯区间，
  统计时直接相加，不需要"扣掉暂停时间"这种容易出错的算法。
- 程序异常退出后重启，按最后一次心跳收盘，不把关机/睡眠时间算进工时。
"""

from __future__ import annotations

from datetime import datetime, timedelta

from ..domain.enums import TaskStatus
from ..domain.models import Session, Task, TimerState
from ..events import TIMER_CHANGED, EventBus
from ..ports.clock import Clock
from ..ports.repository import Repository

# 心跳超过这个间隔，判定进程曾经死过
STALE_HEARTBEAT = timedelta(minutes=3)


class TimerError(RuntimeError):
    pass


class TimerService:
    def __init__(
        self,
        repo: Repository,
        clock: Clock,
        events: EventBus,
        stale_timeout: timedelta = STALE_HEARTBEAT,
    ) -> None:
        self._repo = repo
        self._clock = clock
        self._events = events
        self._stale_timeout = stale_timeout
        self._task_id: str | None = None
        self._session: Session | None = None

    # ---------------- 生命周期 ----------------
    def restore(self) -> None:
        """启动时调用：接续未结算的计时，或对崩溃残留的会话收盘。"""
        self._task_id = None
        self._session = None

        stale = self._repo.open_session()
        if stale is None:
            return

        now = self._clock.now()
        heartbeat = stale.heartbeat_at or stale.started_at

        if now - heartbeat > self._stale_timeout:
            stale.ended_at = heartbeat
            self._repo.update_session(stale)
            self._set_status(stale.task_id, TaskStatus.PAUSED)
            return

        self._task_id = stale.task_id
        self._session = stale

    def heartbeat(self) -> None:
        """界面每 30 秒调一次，用于崩溃恢复定位。"""
        if self._session is None:
            return
        self._session.heartbeat_at = self._clock.now()
        self._repo.update_session(self._session)

    # ---------------- 操作 ----------------
    def start(self, task_id: str) -> TimerState:
        task = self._repo.get_task(task_id)
        if task is None:
            raise TimerError(f"任务不存在: {task_id}")
        if self._task_id == task_id and self._session is not None:
            return self._state(task)  # 幂等

        self._settle_current()
        self._open_session(task)
        self._emit()
        return self._state(task)

    def pause(self) -> TimerState | None:
        if self._task_id is None:
            return None
        task_id = self._task_id
        self._close_session()
        self._set_status(task_id, TaskStatus.PAUSED)
        self._emit()
        task = self._repo.get_task(task_id)
        return self._state(task) if task else None

    def resume(self) -> TimerState | None:
        if self._task_id is None:
            return None
        task = self._repo.get_task(self._task_id)
        if task is None:
            return None
        if self._session is None:
            self._open_session(task)
            self._emit()
        return self._state(task)

    def stop(self, completed: bool = True) -> Session | None:
        if self._task_id is None:
            return None
        task_id = self._task_id
        closed = self._session
        self._close_session()

        task = self._repo.get_task(task_id)
        if task is not None:
            task.status = TaskStatus.DONE if completed else TaskStatus.PENDING
            task.completed_at = self._clock.now() if completed else None
            self._repo.upsert_task(task)

        self._task_id = None
        self._emit()
        return closed

    def switch_to(self, task_id: str) -> TimerState:
        """开始另一个任务。语义同 start，单独留个名字给界面表达意图。"""
        return self.start(task_id)

    # ---------------- 查询 ----------------
    @property
    def current_task_id(self) -> str | None:
        return self._task_id

    @property
    def is_running(self) -> bool:
        return self._session is not None

    def state(self) -> TimerState | None:
        if self._task_id is None:
            return None
        task = self._repo.get_task(self._task_id)
        return self._state(task) if task else None

    # ---------------- 内部 ----------------
    def _state(self, task: Task) -> TimerState:
        now = self._clock.now()
        elapsed = timedelta(0)
        last_start: datetime | None = None
        for session in self._repo.sessions_for_task(task.id):
            elapsed += session.duration(now)
            last_start = session.started_at

        return TimerState(
            task_id=task.id,
            title=task.title,
            quadrant=task.quadrant,
            started_at=last_start or now,
            as_of=now,
            elapsed_seconds=int(elapsed.total_seconds()),
            planned_minutes=task.estimated_minutes,
            is_paused=self._session is None,
            domain=task.domain,
        )

    def _open_session(self, task: Task) -> None:
        now = self._clock.now()
        session = Session(
            task_id=task.id,
            title_snapshot=task.title,
            quadrant_snapshot=task.quadrant,
            started_at=now,
            planned_minutes=task.estimated_minutes,
            heartbeat_at=now,
            domain_snapshot=task.domain,
        )
        self._repo.add_session(session)
        self._session = session
        self._task_id = task.id
        task.status = TaskStatus.RUNNING
        self._repo.upsert_task(task)

    def _close_session(self) -> Session | None:
        if self._session is None:
            return None
        session = self._session
        now = self._clock.now()
        session.ended_at = now
        session.heartbeat_at = now
        self._repo.update_session(session)
        self._session = None
        return session

    def _settle_current(self) -> None:
        """结算当前任务：关掉区间并把任务标记为暂停（不是完成）。

        切换任务时调用。上一个任务的时间不会丢，状态也不是"完成"——它只是被打断了。
        """
        if self._task_id is None:
            return
        previous = self._task_id
        self._close_session()
        self._set_status(previous, TaskStatus.PAUSED)

    def _set_status(self, task_id: str, status: TaskStatus) -> None:
        task = self._repo.get_task(task_id)
        if task is not None:
            task.status = status
            self._repo.upsert_task(task)

    def _emit(self) -> None:
        self._events.publish(TIMER_CHANGED, self.state())
