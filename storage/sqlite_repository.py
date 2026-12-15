"""SQLite 仓储实现。引擎通过 engine.ports.repository.Repository 协议使用它。"""

from __future__ import annotations

import threading
from datetime import date, datetime, time, timedelta
from pathlib import Path

from engine.domain.enums import Domain, PoolStatus, Quadrant, TaskSource, TaskStatus
from engine.domain.models import PoolItem, Session, Task
from engine.domain.period import Period

from .db import connect


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _s(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


class SqliteRepository:
    def __init__(self, path: Path | str | None = None) -> None:
        self._conn = connect(path)
        self._lock = threading.RLock()

    # ---------------- 任务 ----------------
    def upsert_task(self, task: Task) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO tasks (id, title, quadrant, estimated_minutes, status, source,
                                   created_at, completed_at, sort_order, note, day, start_time,
                                   domain, scope, planned_task_id, planned_day)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title,
                    quadrant=excluded.quadrant,
                    estimated_minutes=excluded.estimated_minutes,
                    status=excluded.status,
                    source=excluded.source,
                    completed_at=excluded.completed_at,
                    sort_order=excluded.sort_order,
                    note=excluded.note,
                    day=excluded.day,
                    start_time=excluded.start_time,
                    domain=excluded.domain,
                    scope=excluded.scope,
                    planned_task_id=excluded.planned_task_id,
                    planned_day=excluded.planned_day
                """,
                (
                    task.id,
                    task.title,
                    int(task.quadrant),
                    task.estimated_minutes,
                    str(task.status),
                    str(task.source),
                    _s(task.created_at),
                    _s(task.completed_at),
                    task.sort_order,
                    task.note,
                    task.day.isoformat(),
                    task.start_time.strftime("%H:%M") if task.start_time else None,
                    str(task.domain),
                    str(task.scope),
                    task.planned_task_id,
                    task.planned_day.isoformat() if task.planned_day else None,
                ),
            )
            self._conn.commit()

    def get_task(self, task_id: str) -> Task | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return _row_to_task(row) if row else None

    def list_tasks(self, day: date) -> list[Task]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM tasks WHERE day = ? ORDER BY quadrant, sort_order, created_at",
                (day.isoformat(),),
            ).fetchall()
        return [_row_to_task(r) for r in rows]

    def list_tasks_between(self, start: date, end: date) -> list[Task]:
        """闭区间内的任务。周期视图统计"这段里排了多少活"用，一次查询而不是按天循环。"""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM tasks WHERE day BETWEEN ? AND ? "
                "ORDER BY day, quadrant, sort_order, created_at",
                (start.isoformat(), end.isoformat()),
            ).fetchall()
        return [_row_to_task(r) for r in rows]

    def delete_task(self, task_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            self._conn.commit()

    # ---------------- 计时区间 ----------------
    def add_session(self, session: Session) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO sessions (id, task_id, title_snapshot, quadrant_snapshot,
                                      started_at, ended_at, planned_minutes, heartbeat_at,
                                      domain_snapshot, is_manual)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session.id,
                    session.task_id,
                    session.title_snapshot,
                    int(session.quadrant_snapshot),
                    _s(session.started_at),
                    _s(session.ended_at),
                    session.planned_minutes,
                    _s(session.heartbeat_at),
                    str(session.domain_snapshot),
                    1 if session.is_manual else 0,
                ),
            )
            self._conn.commit()

    def update_session(self, session: Session) -> None:
        """整行覆盖。补录校正会改起止时刻，只更 ended_at 是不够的。"""
        with self._lock:
            self._conn.execute(
                """
                UPDATE sessions SET task_id = ?, title_snapshot = ?, quadrant_snapshot = ?,
                                    started_at = ?, ended_at = ?, planned_minutes = ?,
                                    heartbeat_at = ?, domain_snapshot = ?, is_manual = ?
                WHERE id = ?
                """,
                (
                    session.task_id,
                    session.title_snapshot,
                    int(session.quadrant_snapshot),
                    _s(session.started_at),
                    _s(session.ended_at),
                    session.planned_minutes,
                    _s(session.heartbeat_at),
                    str(session.domain_snapshot),
                    1 if session.is_manual else 0,
                    session.id,
                ),
            )
            self._conn.commit()

    def get_session(self, session_id: str) -> Session | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
        return _row_to_session(row) if row else None

    def delete_session(self, session_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            self._conn.commit()

    def sessions_for_day(self, day: date) -> list[Session]:
        start = datetime.combine(day, time.min)
        end = start + timedelta(days=1)
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM sessions
                WHERE started_at < ? AND (ended_at IS NULL OR ended_at > ?)
                ORDER BY started_at
                """,
                (_s(end), _s(start)),
            ).fetchall()
        return [_row_to_session(r) for r in rows]

    def sessions_for_task(self, task_id: str) -> list[Session]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM sessions WHERE task_id = ? ORDER BY started_at", (task_id,)
            ).fetchall()
        return [_row_to_session(r) for r in rows]

    def open_session(self) -> Session | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM sessions WHERE ended_at IS NULL ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
        return _row_to_session(row) if row else None

    def sessions_between(self, start: date, end: date) -> list[Session]:
        begin = datetime.combine(start, time.min)
        finish = datetime.combine(end + timedelta(days=1), time.min)
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM sessions
                WHERE started_at < ? AND (ended_at IS NULL OR ended_at > ?)
                ORDER BY started_at
                """,
                (_s(finish), _s(begin)),
            ).fetchall()
        return [_row_to_session(r) for r in rows]

    # ---------------- 任务池 ----------------
    def upsert_pool_item(self, item: PoolItem) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO pool_items (id, title, content, submitted_at, project, oa_no,
                                        assigner, candidate, domain, status, created_at,
                                        updated_at, planned_task_id, planned_day, note)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title,
                    content=excluded.content,
                    submitted_at=excluded.submitted_at,
                    project=excluded.project,
                    oa_no=excluded.oa_no,
                    assigner=excluded.assigner,
                    candidate=excluded.candidate,
                    domain=excluded.domain,
                    status=excluded.status,
                    updated_at=excluded.updated_at,
                    planned_task_id=excluded.planned_task_id,
                    planned_day=excluded.planned_day,
                    note=excluded.note
                """,
                (
                    item.id,
                    item.title,
                    item.content,
                    _s(item.submitted_at),
                    item.project,
                    item.oa_no,
                    item.assigner,
                    item.candidate,
                    str(item.domain),
                    str(item.status),
                    _s(item.created_at),
                    _s(item.updated_at),
                    item.planned_task_id,
                    item.planned_day.isoformat() if item.planned_day else None,
                    item.note,
                ),
            )
            self._conn.commit()

    def get_pool_item(self, item_id: str) -> PoolItem | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM pool_items WHERE id = ?", (item_id,)
            ).fetchone()
        return _row_to_pool_item(row) if row else None

    def list_pool_items(self) -> list[PoolItem]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM pool_items ORDER BY submitted_at DESC"
            ).fetchall()
        return [_row_to_pool_item(r) for r in rows]

    def delete_pool_item(self, item_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM pool_items WHERE id = ?", (item_id,))
            self._conn.commit()

    # ---------------- 配置 ----------------
    def get_setting(self, key: str, default: str | None = None) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()


# ---------------- 行映射 ----------------
def _row_to_task(row) -> Task:
    keys = row.keys()
    raw_time = row["start_time"] if "start_time" in keys else None
    raw_domain = row["domain"] if "domain" in keys else Domain.WORK
    raw_scope = row["scope"] if "scope" in keys else Period.DAY
    raw_planned_day = row["planned_day"] if "planned_day" in keys else None
    return Task(
        id=row["id"],
        title=row["title"],
        quadrant=Quadrant(row["quadrant"]),
        estimated_minutes=row["estimated_minutes"],
        status=TaskStatus(row["status"]),
        source=TaskSource(row["source"]),
        created_at=_dt(row["created_at"]) or datetime.now(),
        completed_at=_dt(row["completed_at"]),
        sort_order=row["sort_order"],
        note=row["note"],
        day=date.fromisoformat(row["day"]),
        start_time=time.fromisoformat(raw_time) if raw_time else None,
        domain=Domain(raw_domain or Domain.WORK),
        scope=Period(raw_scope or Period.DAY),
        planned_task_id=row["planned_task_id"] if "planned_task_id" in keys else None,
        planned_day=date.fromisoformat(raw_planned_day) if raw_planned_day else None,
    )


def _row_to_session(row) -> Session:
    keys = row.keys()
    return Session(
        id=row["id"],
        task_id=row["task_id"],
        title_snapshot=row["title_snapshot"],
        quadrant_snapshot=Quadrant(row["quadrant_snapshot"]),
        started_at=_dt(row["started_at"]) or datetime.now(),
        ended_at=_dt(row["ended_at"]),
        planned_minutes=row["planned_minutes"],
        heartbeat_at=_dt(row["heartbeat_at"]),
        domain_snapshot=Domain(row["domain_snapshot"]) if "domain_snapshot" in keys
        and row["domain_snapshot"]
        else Domain.WORK,
        is_manual=bool(row["is_manual"]) if "is_manual" in keys else False,
    )


def _row_to_pool_item(row) -> PoolItem:
    return PoolItem(
        id=row["id"],
        title=row["title"],
        content=row["content"],
        submitted_at=_dt(row["submitted_at"]) or datetime.now(),
        project=row["project"],
        oa_no=row["oa_no"],
        assigner=row["assigner"],
        candidate=row["candidate"],
        domain=Domain(row["domain"] or Domain.WORK),
        status=PoolStatus(row["status"]),
        created_at=_dt(row["created_at"]) or datetime.now(),
        updated_at=_dt(row["updated_at"]) or datetime.now(),
        planned_task_id=row["planned_task_id"],
        planned_day=date.fromisoformat(row["planned_day"]) if row["planned_day"] else None,
        note=row["note"],
    )
