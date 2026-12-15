"""内存仓储：测试与快速演示用。

故意做深拷贝，模拟真实数据库的"必须显式保存"语义——
如果某个 service 忘了 upsert，测试会立刻发现，而不是被对象引用悄悄放过。
"""

from __future__ import annotations

import copy
from datetime import date, datetime, time, timedelta

from engine.domain.models import PoolItem, Session, Task


class InMemoryRepository:
    def __init__(self) -> None:
        self._tasks: dict[str, Task] = {}
        self._sessions: dict[str, Session] = {}
        self._pool: dict[str, PoolItem] = {}
        self._settings: dict[str, str] = {}

    # ---- 任务 ----
    def upsert_task(self, task: Task) -> None:
        self._tasks[task.id] = copy.deepcopy(task)

    def get_task(self, task_id: str) -> Task | None:
        task = self._tasks.get(task_id)
        return copy.deepcopy(task) if task else None

    def list_tasks(self, day: date) -> list[Task]:
        return [copy.deepcopy(t) for t in self._tasks.values() if t.day == day]

    def list_tasks_between(self, start: date, end: date) -> list[Task]:
        found = [t for t in self._tasks.values() if start <= t.day <= end]
        return [copy.deepcopy(t) for t in sorted(found, key=lambda t: t.day)]

    def delete_task(self, task_id: str) -> None:
        self._tasks.pop(task_id, None)

    # ---- 计时区间 ----
    def add_session(self, session: Session) -> None:
        self._sessions[session.id] = copy.deepcopy(session)

    def update_session(self, session: Session) -> None:
        self._sessions[session.id] = copy.deepcopy(session)

    def get_session(self, session_id: str) -> Session | None:
        found = self._sessions.get(session_id)
        return copy.deepcopy(found) if found else None

    def delete_session(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)

    def sessions_for_day(self, day: date) -> list[Session]:
        start = datetime.combine(day, time.min)
        end = start + timedelta(days=1)
        found = []
        for session in self._sessions.values():
            session_end = session.ended_at or datetime.max
            if session.started_at < end and session_end > start:
                found.append(copy.deepcopy(session))
        return sorted(found, key=lambda s: s.started_at)

    def sessions_for_task(self, task_id: str) -> list[Session]:
        found = [s for s in self._sessions.values() if s.task_id == task_id]
        return sorted((copy.deepcopy(s) for s in found), key=lambda s: s.started_at)

    def open_session(self) -> Session | None:
        opened = [s for s in self._sessions.values() if s.ended_at is None]
        if not opened:
            return None
        return copy.deepcopy(max(opened, key=lambda s: s.started_at))

    def sessions_between(self, start: date, end: date) -> list[Session]:
        found: list[Session] = []
        cursor = start
        while cursor <= end:
            found.extend(self.sessions_for_day(cursor))
            cursor += timedelta(days=1)
        return found

    # ---- 任务池 ----
    def upsert_pool_item(self, item: PoolItem) -> None:
        self._pool[item.id] = copy.deepcopy(item)

    def get_pool_item(self, item_id: str) -> PoolItem | None:
        item = self._pool.get(item_id)
        return copy.deepcopy(item) if item else None

    def list_pool_items(self) -> list[PoolItem]:
        items = [copy.deepcopy(i) for i in self._pool.values()]
        return sorted(items, key=lambda i: i.submitted_at, reverse=True)

    def delete_pool_item(self, item_id: str) -> None:
        self._pool.pop(item_id, None)

    # ---- 配置 ----
    def get_setting(self, key: str, default: str | None = None) -> str | None:
        return self._settings.get(key, default)

    def set_setting(self, key: str, value: str) -> None:
        self._settings[key] = value
