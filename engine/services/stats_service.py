"""统计聚合。

口径：
- 实际耗时 = Σ Session 时长，跨天按午夜切分，各归各天
- 象限归属用 Session 的 quadrant_snapshot，任务事后被移动象限不影响历史账
- 领域归属用 Session 的 domain_snapshot，同一条线：事后改归属不改历史账
- 完成率分母排除 dropped，否则"及时止损"反而扣分
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from ..domain.enums import Domain, Quadrant, TaskStatus
from ..domain.guide import guide_for
from ..domain.models import DayStats, QuadrantStat, Session
from ..domain.period import Period, PeriodRange, range_of
from ..ports.clock import Clock
from ..ports.repository import Repository


def split_seconds_by_day(start: datetime, end: datetime) -> dict[date, int]:
    """把一个时间区间按自然日切开。跨夜计时全靠它，别在别处重写。"""
    out: dict[date, int] = {}
    if end <= start:
        return out

    cursor = start
    while cursor < end:
        midnight = datetime.combine(cursor.date() + timedelta(days=1), time.min)
        segment_end = min(end, midnight)
        seconds = int((segment_end - cursor).total_seconds())
        if seconds > 0:
            out[cursor.date()] = out.get(cursor.date(), 0) + seconds
        cursor = segment_end
    return out


class StatsService:
    def __init__(self, repo: Repository, clock: Clock) -> None:
        self._repo = repo
        self._clock = clock

    # ---------------- 单日 ----------------
    def daily(
        self, day: date | None = None, now: datetime | None = None, domain: Domain | None = None
    ) -> DayStats:
        target = day or self._clock.now().date()
        current = now or self._clock.now()

        tasks = self._tasks_on(target, domain)
        sessions = [
            s for s in self._repo.sessions_for_day(target) if self._belongs(s, domain)
        ]

        buckets: dict[Quadrant, int] = {q: 0 for q in Quadrant}
        total = 0
        adhoc = 0
        counted = 0

        task_by_id = {t.id: t for t in self._tasks_on(target, domain)}

        for session in sessions:
            per_day = split_seconds_by_day(session.started_at, session.ended_at or current)
            seconds = per_day.get(target, 0)
            if seconds <= 0:
                continue
            buckets[session.quadrant_snapshot] += seconds
            total += seconds
            counted += 1
            owner = task_by_id.get(session.task_id)
            if owner is not None and owner.is_adhoc:
                adhoc += seconds

        estimated = sum(t.estimated_minutes or 0 for t in tasks) * 60

        return DayStats(
            day=target,
            total_seconds=total,
            estimated_seconds=estimated,
            quadrants=_quadrant_rows(buckets, total),
            task_total=len(tasks),
            task_done=sum(1 for t in tasks if t.status is TaskStatus.DONE),
            task_dropped=sum(1 for t in tasks if t.status is TaskStatus.DROPPED),
            adhoc_seconds=adhoc,
            session_count=counted,
        )

    def aggregate(
        self,
        start: date,
        end: date,
        now: datetime | None = None,
        domain: Domain | None = None,
    ) -> list[DayStats]:
        """按日展开，缺数据的日子补空账，便于画趋势。"""
        days: list[DayStats] = []
        cursor = start
        while cursor <= end:
            days.append(self.daily(cursor, now=now, domain=domain))
            cursor += timedelta(days=1)
        return days

    # ---------------- 区间 ----------------
    def range_total(
        self,
        start: date,
        end: date,
        now: datetime | None = None,
        domain: Domain | None = None,
    ) -> DayStats:
        """把 [start, end] 里的每日账合并成一本。周/月/年共用这一个口径。"""
        rows = self.aggregate(start, end, now=now, domain=domain)

        buckets: dict[Quadrant, int] = {q: 0 for q in Quadrant}
        total = estimated = adhoc = sessions_count = 0
        task_total = task_done = task_dropped = 0

        for row in rows:
            total += row.total_seconds
            estimated += row.estimated_seconds
            adhoc += row.adhoc_seconds
            sessions_count += row.session_count
            task_total += row.task_total
            task_done += row.task_done
            task_dropped += row.task_dropped
            for qs in row.quadrants:
                buckets[qs.quadrant] += qs.seconds

        return DayStats(
            day=start,
            total_seconds=total,
            estimated_seconds=estimated,
            quadrants=_quadrant_rows(buckets, total),
            task_total=task_total,
            task_done=task_done,
            task_dropped=task_dropped,
            adhoc_seconds=adhoc,
            session_count=sessions_count,
        )

    def period_total(
        self,
        period: Period | str,
        anchor: date,
        now: datetime | None = None,
        domain: Domain | None = None,
    ) -> DayStats:
        span = range_of(period, anchor)
        return self.range_total(span.start, span.end, now=now, domain=domain)

    def month_total(
        self, year: int, month: int, now: datetime | None = None, domain: Domain | None = None
    ) -> DayStats:
        start = date(year, month, 1)
        end = date(year + (month == 12), (month % 12) + 1, 1) - timedelta(days=1)
        return self.range_total(start, end, now=now, domain=domain)

    # ---------------- 明细 ----------------
    def task_breakdown(
        self, day: date | None = None, now: datetime | None = None, domain: Domain | None = None
    ) -> list[dict]:
        """每个任务一行：预估 vs 实际，供统计页画对比条。"""
        target = day or self._clock.now().date()
        return self.range_breakdown(target, target, now=now, domain=domain)

    def range_breakdown(
        self,
        start: date,
        end: date,
        now: datetime | None = None,
        domain: Domain | None = None,
    ) -> list[dict]:
        """区间内按任务汇总。周/月/年视图下就是"这段时间都花在哪几个任务上"。"""
        current = now or self._clock.now()
        rows: dict[str, dict] = {}

        cursor = start
        while cursor <= end:
            tasks = {t.id: t for t in self._repo.list_tasks(cursor)}
            for session in self._repo.sessions_for_day(cursor):
                if not self._belongs(session, domain):
                    continue
                seconds = split_seconds_by_day(
                    session.started_at, session.ended_at or current
                ).get(cursor, 0)
                if seconds <= 0:
                    continue
                row = rows.get(session.task_id)
                if row is None:
                    owner = tasks.get(session.task_id)
                    row = {
                        "task_id": session.task_id,
                        "title": owner.title if owner else session.title_snapshot,
                        "quadrant": owner.quadrant if owner else session.quadrant_snapshot,
                        "estimated_seconds": owner.estimated_seconds if owner else None,
                        "actual_seconds": 0,
                    }
                    rows[session.task_id] = row
                row["actual_seconds"] += seconds
            cursor += timedelta(days=1)

        return sorted(rows.values(), key=lambda r: -r["actual_seconds"])

    def period_range(self, period: Period | str, anchor: date) -> PeriodRange:
        return range_of(period, anchor)

    # ---------------- 内部 ----------------
    def _belongs(self, session: Session, domain: Domain | None) -> bool:
        return domain is None or session.domain_snapshot is domain

    def _tasks_on(self, day: date, domain: Domain | None):
        """只算日任务。周/月/年规划锚点可能正好落在今天，但它们不是当天要干的活。"""
        tasks = [t for t in self._repo.list_tasks(day) if t.scope is Period.DAY]
        if domain is None:
            return tasks
        return [t for t in tasks if t.domain is domain]


def _quadrant_rows(buckets: dict[Quadrant, int], total: int) -> list[QuadrantStat]:
    return [
        QuadrantStat(
            quadrant=q,
            seconds=buckets[q],
            ratio=(buckets[q] / total * 100) if total else 0.0,
            target_low=guide_for(q).target_low,
            target_high=guide_for(q).target_high,
        )
        for q in Quadrant
    ]
