"""路径解析与数据库连接。"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path


def _base_dir() -> Path:
    """源码运行时用项目根目录；打包成 exe 后用 exe 所在目录。

    不这样处理的话，onefile 打包后 __file__ 指向临时解压目录，
    data/ 会在临时目录里，程序一退出数据就没了。
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


BASE_DIR = _base_dir()
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "whatfirst.db"
REPORT_DIR = DATA_DIR / "记录"
BACKUP_DIR = DATA_DIR / "backups"

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id                TEXT PRIMARY KEY,
    title             TEXT NOT NULL,
    quadrant          INTEGER NOT NULL,
    estimated_minutes INTEGER,
    status            TEXT NOT NULL,
    source            TEXT NOT NULL,
    created_at        TEXT NOT NULL,
    completed_at      TEXT,
    sort_order        REAL NOT NULL DEFAULT 0,
    note              TEXT NOT NULL DEFAULT '',
    day               TEXT NOT NULL,
    start_time        TEXT,
    domain            TEXT NOT NULL DEFAULT 'work',
    scope             TEXT NOT NULL DEFAULT 'day',
    planned_task_id   TEXT,
    planned_day       TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_day ON tasks(day);

CREATE TABLE IF NOT EXISTS sessions (
    id                TEXT PRIMARY KEY,
    task_id           TEXT NOT NULL,
    title_snapshot    TEXT NOT NULL,
    quadrant_snapshot INTEGER NOT NULL,
    started_at        TEXT NOT NULL,
    ended_at          TEXT,
    planned_minutes   INTEGER,
    heartbeat_at      TEXT,
    domain_snapshot   TEXT NOT NULL DEFAULT 'work',
    is_manual         INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_sessions_started ON sessions(started_at);
CREATE INDEX IF NOT EXISTS idx_sessions_task ON sessions(task_id);

CREATE TABLE IF NOT EXISTS pool_items (
    id               TEXT PRIMARY KEY,
    title            TEXT NOT NULL,
    content          TEXT NOT NULL DEFAULT '',
    submitted_at     TEXT NOT NULL,
    project          TEXT NOT NULL DEFAULT '',
    oa_no            TEXT NOT NULL DEFAULT '',
    assigner         TEXT NOT NULL DEFAULT '',
    candidate        TEXT NOT NULL DEFAULT '',
    domain           TEXT NOT NULL DEFAULT 'work',
    status           TEXT NOT NULL DEFAULT 'waiting',
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    planned_task_id  TEXT,
    planned_day      TEXT,
    note             TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_pool_status ON pool_items(status);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# 老库补列：{表: {列名: 声明}}。SQLite 没有 ADD COLUMN IF NOT EXISTS，只能先查结构。
ADDED_COLUMNS: dict[str, dict[str, str]] = {
    "tasks": {
        "start_time": "TEXT",
        "domain": "TEXT NOT NULL DEFAULT 'work'",
        "scope": "TEXT NOT NULL DEFAULT 'day'",
        "planned_task_id": "TEXT",
        "planned_day": "TEXT",
    },
    "sessions": {
        "domain_snapshot": "TEXT NOT NULL DEFAULT 'work'",
        "is_manual": "INTEGER NOT NULL DEFAULT 0",
    },
}


def ensure_dirs() -> None:
    for folder in (DATA_DIR, REPORT_DIR, BACKUP_DIR):
        folder.mkdir(parents=True, exist_ok=True)


def _migrate(conn: sqlite3.Connection) -> None:
    """老库补列。数据一行不动，只加列并给默认值。"""
    changed = False
    for table, columns in ADDED_COLUMNS.items():
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        for name, declaration in columns.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")
                changed = True
    if changed:
        conn.commit()
    # 依赖新列的索引必须等补完列再建，否则老库启动时会报 no such column
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_scope_day ON tasks(scope, day)")
    conn.commit()


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    """打开连接并建表。WAL 模式让"边写边读"不会互相阻塞。"""
    ensure_dirs()
    target = Path(path) if path else DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    conn.commit()
    _migrate(conn)
    return conn
