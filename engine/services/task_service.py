"""任务编排：增删改、换象限、排期、排序、挑下一个该做的。

两种东西共用一张表，靠 scope 区分：
- 日任务（scope=DAY）：某一天要做的事，可计时、进统计、进提醒。
- 周期规划（scope=WEEK/MONTH/YEAR）：那一周/月/年的方向性安排，不计时、不进统计。

规划条目的 day 统一存该周期第一天（周一 / 1 号 / 1 月 1 日），
这样查"这一周的规划"就是一次等值查询，不需要范围扫描。
"""

from __future__ import annotations

from datetime import date, time, timedelta

from ..domain.enums import Domain, Quadrant, TaskSource, TaskStatus
from ..domain.models import Task
from ..domain.period import Period, range_of
from ..events import TASK_CHANGED, EventBus
from ..ports.clock import Clock
from ..ports.repository import Repository


class TaskError(ValueError):
    pass


def _parse_time(value: object) -> time | None:
    """接受 time 实例或 "HH:MM" 字符串；空值表示不指定时刻。"""
    if value is None or value == "":
        return None
    if isinstance(value, time):
        return value.replace(second=0, microsecond=0)
    text = str(value).strip()
    if not text:
        return None
    try:
        hours, minutes = text.split(":")[:2]
        return time(int(hours), int(minutes))
    except (ValueError, TypeError) as error:
        raise TaskError(f"时间格式应为 HH:MM，收到: {value}") from error


def _parse_day(value: object) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as error:
        raise TaskError(f"日期格式应为 YYYY-MM-DD，收到: {value}") from error


def _parse_scope(value: object) -> Period:
    try:
        return Period.parse(value)
    except ValueError as error:
        raise TaskError(f"未知规划周期: {value}") from error


class TaskService:
    def __init__(self, repo: Repository, clock: Clock, events: EventBus) -> None:
        self._repo = repo
        self._clock = clock
        self._events = events

    # ---------------- 写 ----------------
    def add(
        self,
        title: str,
        quadrant: Quadrant,
        minutes: int | None = None,
        source: TaskSource = TaskSource.PLANNED,
        day: date | None = None,
        start_time: time | str | None = None,
        domain: Domain = Domain.WORK,
        scope: Period | str = Period.DAY,
    ) -> Task:
        title = title.strip()
        if not title:
            raise TaskError("任务标题不能为空")
        if minutes is not None and minutes <= 0:
            minutes = None

        target_scope = _parse_scope(scope)
        target_day = _parse_day(day) or self._clock.now().date()
        try:
            target_domain = Domain.parse(domain)
        except ValueError as error:
            raise TaskError(str(error)) from error

        # 周期规划落到该周期第一天；日任务保持原样
        anchor = range_of(target_scope, target_day).start
        task = Task(
            title=title,
            quadrant=quadrant,
            estimated_minutes=minutes,
            source=source,
            created_at=self._clock.now(),
            day=anchor,
            # 规划层不计时，时刻字段对它没有意义
            start_time=None if target_scope is not Period.DAY else _parse_time(start_time),
            sort_order=self._next_order(anchor, quadrant, target_domain, target_scope),
            domain=target_domain,
            scope=target_scope,
        )
        self._repo.upsert_task(task)
        self._emit(task)
        return task

    def update(self, task_id: str, **fields: object) -> Task:
        task = self._require(task_id)
        allowed = {
            "title",
            "estimated_minutes",
            "note",
            "sort_order",
            "quadrant",
            "day",
            "start_time",
            "domain",
            "scope",
            "planned_task_id",
            "planned_day",
        }
        moved_scope = False
        for key, value in fields.items():
            if key not in allowed:
                raise TaskError(f"不支持修改字段: {key}")
            if key == "title":
                text = str(value).strip()
                if not text:
                    raise TaskError("任务标题不能为空")
                task.title = text
            elif key == "estimated_minutes":
                minutes = value if value is None else int(value)
                task.estimated_minutes = minutes if minutes and minutes > 0 else None
            elif key == "quadrant":
                task.quadrant = Quadrant(int(value))
            elif key == "domain":
                task.domain = Domain.parse(value)
            elif key == "day":
                task.day = _parse_day(value) or task.day
                moved_scope = True
            elif key == "scope":
                task.scope = _parse_scope(value)
                moved_scope = True
            elif key == "start_time":
                task.start_time = _parse_time(value)
            elif key == "planned_day":
                task.planned_day = _parse_day(value)
            else:
                setattr(task, key, value)

        if moved_scope:
            # 换了日子或层级就重新落到周期锚点，并把规划层的时刻清掉
            task.day = range_of(task.scope, task.day).start
            if task.scope is not Period.DAY:
                task.start_time = None
        self._repo.upsert_task(task)
        self._emit(task)
        return task

    def reschedule(
        self, task_id: str, day: date | None, start_time: time | str | None
    ) -> Task:
        """一次性改排期。挪到别的日子时不重置象限内顺序。"""
        return self.update(task_id, day=day, start_time=start_time)

    def move(self, task_id: str, quadrant: Quadrant, sort_order: float | None = None) -> Task:
        task = self._require(task_id)
        task.quadrant = Quadrant(int(quadrant))
        task.sort_order = (
            self._next_order(task.day, task.quadrant, task.domain, task.scope)
            if sort_order is None
            else sort_order
        )
        self._repo.upsert_task(task)
        self._emit(task)
        return task

    def complete(self, task_id: str) -> Task:
        task = self._require(task_id)
        task.status = TaskStatus.DONE
        task.completed_at = self._clock.now()
        self._repo.upsert_task(task)
        self._emit(task)
        return task

    def drop(self, task_id: str) -> Task:
        task = self._require(task_id)
        task.status = TaskStatus.DROPPED
        task.completed_at = self._clock.now()
        self._repo.upsert_task(task)
        self._emit(task)
        return task

    def reopen(self, task_id: str) -> Task:
        task = self._require(task_id)
        task.status = TaskStatus.PENDING
        task.completed_at = None
        self._repo.upsert_task(task)
        self._emit(task)
        return task

    def delete(self, task_id: str) -> None:
        self._repo.delete_task(task_id)
        self._events.publish(TASK_CHANGED, {"deleted": task_id})

    def drop_to_day(
        self,
        task_id: str,
        day: date,
        minutes: int | None = None,
        start_time: time | str | None = None,
        title: str | None = None,
    ) -> Task:
        """把周/月/年规划落到具体某天，生成一条可计时的日任务。

        原规划条目保留（一个规划往往要拆成好几天），只回写最近一次的落点，
        这样回头看"这条规划排出去没有"时不用猜。
        """
        plan = self._require(task_id)
        if plan.scope is Period.DAY:
            raise TaskError("这条已经是当天任务，不用再往下排")

        child = self.add(
            title or plan.title,
            plan.quadrant,
            plan.estimated_minutes if minutes is None else minutes,
            TaskSource.PLANNED,
            day,
            start_time,
            plan.domain,
            Period.DAY,
        )
        plan.planned_task_id = child.id
        plan.planned_day = child.day
        self._repo.upsert_task(plan)
        self._emit(plan)
        return child

    # ---------------- 读 ----------------
    def list(
        self,
        day: date | None = None,
        domain: Domain | None = None,
        scope: Period | str = Period.DAY,
    ) -> list[Task]:
        target_scope = _parse_scope(scope)
        target = day or self._clock.now().date()
        anchor = range_of(target_scope, target).start
        tasks = [t for t in self._repo.list_tasks(anchor) if t.scope is target_scope]
        if domain is not None:
            tasks = [t for t in tasks if t.domain is domain]
        return sorted(tasks, key=_order_key)

    def by_quadrant(
        self,
        day: date | None = None,
        domain: Domain | None = None,
        scope: Period | str = Period.DAY,
    ) -> dict[Quadrant, list[Task]]:
        buckets: dict[Quadrant, list[Task]] = {q: [] for q in Quadrant}
        for task in self.list(day, domain, scope):
            buckets[task.quadrant].append(task)
        return buckets

    def next_task(
        self,
        day: date | None = None,
        exclude: set[str] | None = None,
        domain: Domain | None = None,
    ) -> Task | None:
        """按 Q1→Q2→Q3→Q4、象限内按计划时刻/手排顺序，取第一个未完成的。

        "下一个该做哪个"永远只在日任务里挑 —— 周规划不是拿来计时的。
        """
        skip = exclude or set()
        tasks = self.list(day, domain, Period.DAY)
        for quadrant in Quadrant:
            for task in tasks:
                if task.quadrant is not quadrant:
                    continue
                if task.id in skip:
                    continue
                if task.status in (TaskStatus.PENDING, TaskStatus.PAUSED):
                    return task
        return None

    def summary(self, day: date | None = None, domain: Domain | None = None) -> dict[str, int]:
        tasks = self.list(day, domain)
        done = sum(1 for t in tasks if t.status is TaskStatus.DONE)
        planned_minutes = sum(t.estimated_minutes or 0 for t in tasks)
        return {
            "total": len(tasks),
            "done": done,
            "planned_minutes": planned_minutes,
        }

    def plan_summary(
        self,
        period: Period | str,
        anchor: date,
        domain: Domain | None = None,
    ) -> dict:
        """周期视图要的一屏数字：这一层的规划几条、下面实际排了多少活。"""
        target_scope = _parse_scope(period)
        span = range_of(target_scope, anchor)
        plans = self.list(span.start, domain, target_scope)
        execution = self.execution_counts(span.start, span.end, domain)
        return {
            "range": span,
            "total": len(plans),
            "done": sum(1 for t in plans if t.status is TaskStatus.DONE),
            "open": sum(1 for t in plans if t.status.is_open),
            "execution": execution,
            "execution_total": sum(row["total"] for row in execution.values()),
        }

    def execution_counts(
        self, start: date, end: date, domain: Domain | None = None
    ) -> dict[Quadrant, dict[str, int]]:
        """区间内每个象限排了多少条日任务。周期视图下用它提示"下面已经排了活"。"""
        tasks = [t for t in self._repo.list_tasks_between(start, end) if t.scope is Period.DAY]
        if domain is not None:
            tasks = [t for t in tasks if t.domain is domain]
        buckets = {q: {"total": 0, "open": 0, "done": 0} for q in Quadrant}
        for task in tasks:
            row = buckets[task.quadrant]
            row["total"] += 1
            if task.status is TaskStatus.DONE:
                row["done"] += 1
            elif task.status.is_open:
                row["open"] += 1
        return buckets

    def overview(
        self, start: date, days: int = 7, domain: Domain | None = None
    ) -> list[dict]:
        """未来若干天的安排概览，给日期条用。只数日任务。"""
        rows: list[dict] = []
        for offset in range(days):
            day = start + timedelta(days=offset)
            tasks = self.list(day, domain)
            open_tasks = [t for t in tasks if t.status.is_open]
            rows.append(
                {
                    "day": day,
                    "total": len(tasks),
                    "open": len(open_tasks),
                    "done": sum(1 for t in tasks if t.status is TaskStatus.DONE),
                    "open_minutes": sum(t.estimated_minutes or 0 for t in open_tasks),
                    "planned_minutes": sum(t.estimated_minutes or 0 for t in tasks),
                }
            )
        return rows

    def counts(self, start: date, end: date, domain: Domain | None = None) -> dict[date, int]:
        """区间内每天的任务数，日历上标点用。只数日任务。"""
        result: dict[date, int] = {}
        cursor = start
        while cursor <= end:
            total = len(self.list(cursor, domain))
            if total:
                result[cursor] = total
            cursor += timedelta(days=1)
        return result

    def carry_over(self, task_id: str) -> Task:
        """把没做完的任务顺延到今天。"""
        return self.update(task_id, day=self._clock.now().date(), scope=Period.DAY)

    # ---------------- 内部 ----------------
    def _require(self, task_id: str) -> Task:
        task = self._repo.get_task(task_id)
        if task is None:
            raise TaskError(f"任务不存在: {task_id}")
        return task

    def _next_order(
        self, day: date, quadrant: Quadrant, domain: Domain, scope: Period = Period.DAY
    ) -> float:
        same = [
            t for t in self._repo.list_tasks(day)
            if t.quadrant is quadrant and t.domain is domain and t.scope is scope
        ]
        return max((t.sort_order for t in same), default=0.0) + 1.0

    def _emit(self, task: Task) -> None:
        self._events.publish(TASK_CHANGED, task)


def _order_key(task: Task) -> tuple:
    """象限优先；象限内有计划时刻的按时刻排前面，没设时刻的按手排顺序跟在后面。"""
    if task.start_time is None:
        return (int(task.quadrant), 1, 0, task.sort_order, task.created_at)
    minutes = task.start_time.hour * 60 + task.start_time.minute
    return (int(task.quadrant), 0, minutes, task.sort_order, task.created_at)
