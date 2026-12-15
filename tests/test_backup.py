"""备份：跨天留一份、版本变了留「升级前」快照、每日备份最多留 10 份。"""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from storage.backup import KEEP_DAILY, maintain, prune, snapshot  # noqa: E402


def make_db(path: Path, rows: int = 3) -> Path:
    """造一个带 WAL 的库：只有 backup API 能把它完整搬走。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE tasks (id TEXT PRIMARY KEY, title TEXT)")
    conn.executemany(
        "INSERT INTO tasks VALUES (?, ?)", [(f"t{i}", f"任务{i}") for i in range(rows)]
    )
    conn.commit()
    conn.close()
    return path


class BackupTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.db = make_db(self.root / "whatfirst.db", 5)
        self.backups = self.root / "backups"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_snapshot_copies_rows_including_wal(self) -> None:
        dest = snapshot(self.db, self.backups, "手动-1")
        self.assertIsNotNone(dest)
        conn = sqlite3.connect(str(dest))
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 5)
        finally:
            conn.close()

    def test_missing_db_returns_none(self) -> None:
        self.assertIsNone(snapshot(self.root / "nope.db", self.backups, "x"))

    def test_daily_backup_only_once_per_day(self) -> None:
        notes = maintain(self.db, self.backups, "1.4.0", today=date(2026, 11, 20))
        self.assertTrue(any("每日" in n for n in notes))
        again = maintain(self.db, self.backups, "1.4.0", today=date(2026, 11, 20))
        self.assertEqual(again, [])
        self.assertEqual(len(list(self.backups.glob("每日-*.db"))), 1)

    def test_version_change_keeps_pre_upgrade_snapshot(self) -> None:
        maintain(self.db, self.backups, "1.3.0", today=date(2026, 11, 19))
        notes = maintain(self.db, self.backups, "1.4.0", today=date(2026, 11, 20))
        self.assertTrue(any("升级前" in n for n in notes))
        shots = list(self.backups.glob("升级前-v1.3.0-*.db"))
        self.assertEqual(len(shots), 1)
        marker = (self.root / ".app_version").read_text(encoding="utf-8").strip()
        self.assertEqual(marker, "1.4.0")

    def test_prune_keeps_newest_daily_only(self) -> None:
        for index in range(KEEP_DAILY + 4):
            snapshot(self.db, self.backups, f"每日-2026-01-{index + 1:02d}")
        manual = snapshot(self.db, self.backups, "手动-keep")
        prune(self.backups, KEEP_DAILY)
        self.assertEqual(len(list(self.backups.glob("每日-*.db"))), KEEP_DAILY)
        self.assertTrue(manual.exists(), "手动备份不该被清掉")


if __name__ == "__main__":
    unittest.main(verbosity=2)
