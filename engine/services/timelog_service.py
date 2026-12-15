"""事后补录与校正工时。

场景很具体：忙起来忘了点开始，或者这事压根没进过四象限，做完才想起来。
这一层负责把那段时间补进 Session 表 —— 统计的真值仍然是 Session，
补录只是插一条 is_manual=True 的区间，和计时器跑出来的结构完全一样，
所以统计、台账、占比不需要为它开任何特例。

三条规则值得记住：
1. 时间轴不重复记账。补录/校正时会把同一任务身上重叠的旧区间裁掉，
   统计口径永远等于"这些区间并集的长度"。否则补一次就多算一段。
2. 补录不能落在未来，也不能跨过午夜 —— 跨天会让这一天的时间莫名其妙多出一截。
3. 正在跑的那条区间不给改（它还没结束），先停掉再说。
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from ..domain.models import Session, Task, TimeLogEntry
from ..events import TIMELOG_CHANGED, EventBus
from ..ports.clock import Clock
from ..ports.repository import Repository

MINUTE = timedelta(minutes=1)


class TimeLogError(ValueError):
    pass


def _parse_day(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as error:
        raise TimeLogError(f"日期格式应为 YYYY-MM-DD，收到: {value}") from error


def _parse_time(value: object) -> time:
    if isinstance(value, datetime):
        return value.time().replace(second=0, microsecond=0)
    if isinstance(value, time):
        return value.replace(second=0, microsecond=0)
    text = str(value).strip()
    try:
        hours, minutes = text.split(":")[:2]
        return time(int(hours), int(minutes))
    except (ValueError, TypeError) as error:
        raise TimeLogError(f"时间格式应为 HH:MM，收到: {value}") from error


class TimeLogService:
    def __init__(self, repo: Repository, clock: Clock, events: EventBus) -> None:
        self._repo = repo
        self._clock = clock
        self._events = events

    # ---------------- 读 ----------------
    def entries(self, task_id: str, day: date | None = None) -> list[TimeLogEntry]:
        """某任务的工时记录，新的在前。给 day 就只看那天开始的记录。"""
        now = self._clock.now()
        target = _parse_day(day) if day is not None else None
        rows = []
        for session in self._repo.sessions_for_task(task_id):
            if target is not None and session.started_at.date() != target:
                continue
            rows.append(
                TimeLogEntry(
                    session_id=session.id,
                    started_at=session.started_at,
                    ended_at=session.ended_at,
                    seconds=int(session.duration(now).total_seconds()),
                    is_manual=session.is_manual,
                )
            )
        return sorted(rows, key=lambda e: e.started_at, reverse=True)

    def day_seconds(self, task_id: str, day: date) -> int:
        """该任务在某天投了多少秒。跟统计口径一致：按自然日切分。"""
        start = datetime.combine(day, time.min)
        end = start + timedelta(days=1)
        now = self._clock.now()
        total = 0.0
        for session in self._repo.sessions_for_task(task_id):
            s_end = session.ended_at or now
            low = max(session.started_at, start)
            high = min(s_end, end)
            if high > low:
                total += (high - low).total_seconds()
        return int(total)

    # ---------------- 写 ----------------
    def add(
        self,
        task_id: str,
        day: date | str,
        start: time | str,
        minutes: int,
    ) -> TimeLogEntry:
        """补一笔。start 是开始时刻，minutes 是做了多久，结束时刻自动算。"""
        task = self._require(task_id)
        start_at, end_at = self._window(day, start, minutes)
        self._claim(task, start_at, end_at, skip_id=None)
        session = self._make(task, start_at, end_at, manual=True)
        self._repo.add_session(session)
        self._emit(task.id)
        return self._entry(session)

    def update(self, session_id: str, day: date | str, start: time | str, minutes: int) -> TimeLogEntry:
        """校正一条已有记录。改过就算手工记录，因为它已经不是计时器的原样产物。"""
        session = self._repo.get_session(session_id)
        if session is None:
            raise TimeLogError("这条记录已经不存在了")
        if session.ended_at is None:
            raise TimeLogError("这条还在计时，先结束再校正")
        task = self._require(session.task_id)
        start_at, end_at = self._window(day, start, minutes)
        self._claim(task, start_at, end_at, skip_id=session.id)
        session.started_at = start_at
        session.ended_at = end_at
        session.heartbeat_at = end_at
        session.is_manual = True
        self._repo.update_session(session)
        self._emit(task.id)
        return self._entry(session)

    def delete(self, session_id: str) -> None:
        session = self._repo.get_session(session_id)
        if session is None:
            return
        if session.ended_at is None:
            raise TimeLogError("这条还在计时，先结束再删除")
        self._repo.delete_session(session_id)
        self._emit(session.task_id)

    def set_day_total(self, task_id: str, day: date | str, minutes: int) -> int:
        """把这天该任务的总额直接设成 minutes。

        回忆总会有点偏差，一条条改太慢："这天其实是三小时，不是五小时"——
        这句话就是调用它的理由。会把那天该任务的旧区间全部换成一条手工记录。
        """
        task = self._require(task_id)
        target = _parse_day(day)
        minutes = int(minutes)
        if minutes < 0:
            raise TimeLogError("总时长不能是负数")
        if minutes > 24 * 60:
            raise TimeLogError("一天最多 24 小时")

        day_start = datetime.combine(target, time.min)
        day_end = day_start + timedelta(days=1)
        now = self._clock.now()

        involved = [
            s
            for s in self._repo.sessions_for_task(task.id)
            if s.started_at < day_end and (s.ended_at or now) > day_start
        ]
        if any(s.ended_at is None for s in involved):
            raise TimeLogError("这条任务正在计时，先结束再校正总时长")
        if minutes == 0:
            for session in involved:
                self._carve(session, day_start, day_end)
            self._emit(task.id)
            return 0

        # 锚点：那天最后一次投入的结束时刻；没有就取现在（未来日期取那天末尾）
        anchor = max((min(s.ended_at, day_end) for s in involved), default=None)
        if anchor is None:
            anchor = min(now, day_end) if target <= now.date() else day_end

        for session in involved:
            self._carve(session, day_start, day_end)

        start_at = anchor - timedelta(minutes=minutes)
        end_at = anchor
        if start_at < day_start:
            start_at = day_start
            end_at = day_start + timedelta(minutes=minutes)

        session = self._make(task, start_at, end_at, manual=True)
        self._repo.add_session(session)
        self._emit(task.id)
        return int((end_at - start_at).total_seconds() // 60)

    # ---------------- 内部 ----------------
    def _require(self, task_id: str) -> Task:
        task = self._repo.get_task(task_id)
        if task is None:
            raise TimeLogError(f"任务不存在: {task_id}")
        return task

    def _window(self, day: date | str, start: time | str, minutes: int) -> tuple[datetime, datetime]:
        target = _parse_day(day)
        minutes = int(minutes)
        if minutes <= 0:
            raise TimeLogError("时长要大于 0 分钟")
        start_at = datetime.combine(target, _parse_time(start))
        end_at = start_at + timedelta(minutes=minutes)
        day_end = datetime.combine(target + timedelta(days=1), time.min)
        if end_at > day_end:
            raise TimeLogError("这条会跨过午夜，请拆成两条记录")
        if end_at > self._clock.now():
            raise TimeLogError("结束时刻还没到，先把开始时刻往前挪")
        return start_at, end_at

    def _claim(
        self, task: Task, start: datetime, end: datetime, skip_id: str | None
    ) -> None:
        """占住 [start, end)：同任务身上重叠的旧区间裁掉，正在跑的直接拒绝。"""
        now = self._clock.now()
        for session in self._repo.sessions_for_task(task.id):
            if session.id == skip_id:
                continue
            session_end = session.ended_at or now
            if session_end <= start or session.started_at >= end:
                continue
            if session.ended_at is None:
                raise TimeLogError("这条任务正在计时，先把它停掉再补录")
            self._carve(session, start, end)

    def _carve(self, session: Session, start: datetime, end: datetime) -> None:
        """把 [start, end) 从 session 里挖掉，剩下的碎片原样留下。"""
        session_end = session.ended_at
        if session_end is None:
            return
        pieces: list[tuple[datetime, datetime]] = []
        if session.started_at < start:
            pieces.append((session.started_at, min(session_end, start)))
        if session_end > end:
            pieces.append((max(session.started_at, end), session_end))

        self._repo.delete_session(session.id)
        for low, high in pieces:
            if high <= low:
                continue
            self._repo.add_session(
                Session(
                    task_id=session.task_id,
                    title_snapshot=session.title_snapshot,
                    quadrant_snapshot=session.quadrant_snapshot,
                    started_at=low,
                    ended_at=high,
                    planned_minutes=session.planned_minutes,
                    heartbeat_at=high,
                    domain_snapshot=session.domain_snapshot,
                    is_manual=session.is_manual,
                )
            )

    def _make(self, task: Task, start: datetime, end: datetime, manual: bool) -> Session:
        return Session(
            task_id=task.id,
            title_snapshot=task.title,
            quadrant_snapshot=task.quadrant,
            started_at=start,
            ended_at=end,
            planned_minutes=task.estimated_minutes,
            heartbeat_at=end,
            domain_snapshot=task.domain,
            is_manual=manual,
        )

    def _entry(self, session: Session) -> TimeLogEntry:
        return TimeLogEntry(
            session_id=session.id,
            started_at=session.started_at,
            ended_at=session.ended_at,
            seconds=int(session.duration(self._clock.now()).total_seconds()),
            is_manual=session.is_manual,
        )

    def _emit(self, task_id: str) -> None:
        self._events.publish(TIMELOG_CHANGED, task_id)
