"""事后补录 / 校正工时的测试。

守的是三条线：
1. 补录进的是 Session 表，统计口径不需要为它开特例；
2. 时间轴不重复记账 —— 重叠部分被裁掉，总额等于区间并集；
3. 正在跑的区间不给改，未来与跨午夜的时间不给记。
"""

from __future__ import annotations

import sys
import unittest
from datetime import date, datetime, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.api import Engine  # noqa: E402
from engine.domain.enums import Quadrant, TaskStatus  # noqa: E402
from engine.ports.clock import FakeClock  # noqa: E402
from engine.services.timelog_service import TimeLogError  # noqa: E402
from storage.memory_repository import InMemoryRepository  # noqa: E402

DAY = date(2026, 11, 20)


def build(start: datetime | None = None) -> tuple[Engine, FakeClock]:
    """默认傍晚，这样"补录当天白天"永远落在过去，不会被"未来时刻"挡住。"""
    clock = FakeClock(start or datetime(2026, 11, 20, 20, 0))
    return Engine(InMemoryRepository(), clock), clock


def task_of(engine: Engine, title: str = "写标书", minutes: int | None = 60):
    return engine.add_task(title, Quadrant.Q1, minutes, day=DAY)


class ManualEntryTests(unittest.TestCase):
    def test_manual_time_lands_in_daily_stats(self) -> None:
        engine, _ = build()
        task = task_of(engine)
        engine.timelog_add(task.id, DAY, time(9, 0), 90)

        stats = engine.daily_stats(DAY)
        self.assertEqual(stats.total_seconds, 90 * 60)
        self.assertEqual(stats.session_count, 1)

    def test_manual_entry_is_flagged(self) -> None:
        engine, clock = build(datetime(2026, 11, 20, 9, 0))
        task = task_of(engine)

        engine.start(task.id)
        clock.advance(minutes=30)
        engine.stop(completed=False)
        clock.advance(hours=2)
        engine.timelog_add(task.id, DAY, time(11, 0), 20)

        entries = engine.timelog_entries(task.id, DAY)
        self.assertEqual(len(entries), 2)
        self.assertTrue(entries[0].is_manual)      # 11:00 那条是补录，排在最前
        self.assertFalse(entries[-1].is_manual)    # 9:00 那条是计时器原样记的

    def test_manual_time_shows_in_task_total(self) -> None:
        engine, _ = build()
        task = task_of(engine)
        engine.timelog_add(task.id, DAY, time(9, 0), 45)
        self.assertEqual(engine.task_actual_seconds(task.id), 45 * 60)
        self.assertEqual(engine.timelog_day_seconds(task.id, DAY), 45 * 60)

    def test_other_task_is_not_touched(self) -> None:
        engine, _ = build()
        first = task_of(engine, "写标书")
        second = task_of(engine, "开会")
        engine.timelog_add(first.id, DAY, time(9, 0), 30)
        self.assertEqual(engine.task_actual_seconds(second.id), 0)


class OverlapTests(unittest.TestCase):
    def test_overlap_is_absorbed_not_double_counted(self) -> None:
        """计时跑出 9:00-10:00，事后补录 9:30 起 90 分钟 → 并集 2 小时。"""
        engine, clock = build(datetime(2026, 11, 20, 9, 0))
        task = task_of(engine)

        engine.start(task.id)
        clock.advance(minutes=60)
        engine.stop(completed=False)
        clock.advance(hours=2)

        engine.timelog_add(task.id, DAY, time(9, 30), 90)

        self.assertEqual(engine.task_actual_seconds(task.id), 2 * 3600)
        self.assertEqual(engine.daily_stats(DAY).total_seconds, 2 * 3600)

    def test_fully_covering_entry_replaces_timer_range(self) -> None:
        engine, clock = build(datetime(2026, 11, 20, 9, 0))
        task = task_of(engine)

        engine.start(task.id)
        clock.advance(minutes=20)
        engine.stop(completed=False)
        clock.advance(hours=1)

        engine.timelog_add(task.id, DAY, time(9, 0), 60)

        entries = engine.timelog_entries(task.id, DAY)
        self.assertEqual(len(entries), 1)
        self.assertTrue(entries[0].is_manual)
        self.assertEqual(entries[0].seconds, 3600)


class GuardTests(unittest.TestCase):
    def test_zero_or_negative_minutes_rejected(self) -> None:
        engine, _ = build()
        task = task_of(engine)
        for minutes in (0, -30):
            with self.assertRaises(TimeLogError):
                engine.timelog_add(task.id, DAY, time(9, 0), minutes)

    def test_future_end_rejected(self) -> None:
        engine, clock = build(datetime(2026, 11, 20, 9, 0))
        task = task_of(engine)
        clock.advance(minutes=30)   # 现在 09:30
        with self.assertRaises(TimeLogError):
            engine.timelog_add(task.id, DAY, time(9, 0), 60)

    def test_crossing_midnight_rejected(self) -> None:
        engine, clock = build(datetime(2026, 11, 21, 0, 30))
        task = task_of(engine)
        with self.assertRaises(TimeLogError):
            engine.timelog_add(task.id, DAY, time(23, 30), 60)

    def test_midnight_boundary_is_allowed(self) -> None:
        engine, clock = build(datetime(2026, 11, 21, 0, 30))
        task = task_of(engine)
        entry = engine.timelog_add(task.id, DAY, time(23, 0), 60)
        self.assertEqual(entry.seconds, 3600)

    def test_running_session_blocks_adjustments(self) -> None:
        engine, clock = build(datetime(2026, 11, 20, 9, 0))
        task = task_of(engine)
        engine.start(task.id)
        clock.advance(minutes=10)

        with self.assertRaises(TimeLogError):
            engine.timelog_add(task.id, DAY, time(9, 5), 5)

        running = engine.timelog_entries(task.id, DAY)[0]
        self.assertTrue(running.is_running)
        with self.assertRaises(TimeLogError):
            engine.timelog_update(running.session_id, DAY, time(9, 0), 5)
        with self.assertRaises(TimeLogError):
            engine.timelog_delete(running.session_id)


class CorrectionTests(unittest.TestCase):
    def test_update_changes_total(self) -> None:
        engine, _ = build()
        task = task_of(engine)
        entry = engine.timelog_add(task.id, DAY, time(9, 0), 30)

        engine.timelog_update(entry.session_id, DAY, time(9, 0), 45)

        self.assertEqual(engine.task_actual_seconds(task.id), 45 * 60)
        self.assertEqual(len(engine.timelog_entries(task.id, DAY)), 1)

    def test_editing_automatic_record_marks_it_manual(self) -> None:
        engine, clock = build(datetime(2026, 11, 20, 9, 0))
        task = task_of(engine)

        engine.start(task.id)
        clock.advance(minutes=30)
        engine.stop(completed=False)
        session = engine.timelog_entries(task.id, DAY)[0]
        self.assertFalse(session.is_manual)

        engine.timelog_update(session.session_id, DAY, time(9, 0), 20)

        after = engine.timelog_entries(task.id, DAY)[0]
        self.assertTrue(after.is_manual)
        self.assertEqual(engine.task_actual_seconds(task.id), 20 * 60)

    def test_delete_removes_time(self) -> None:
        engine, _ = build()
        task = task_of(engine)
        entry = engine.timelog_add(task.id, DAY, time(9, 0), 30)
        engine.timelog_delete(entry.session_id)
        self.assertEqual(engine.task_actual_seconds(task.id), 0)
        self.assertEqual(engine.daily_stats(DAY).total_seconds, 0)


class SetDayTotalTests(unittest.TestCase):
    def test_total_is_set_exactly(self) -> None:
        engine, clock = build(datetime(2026, 11, 20, 9, 0))
        task = task_of(engine)

        engine.start(task.id)
        clock.advance(minutes=60)
        engine.stop(completed=False)
        clock.advance(hours=2)
        engine.timelog_add(task.id, DAY, time(10, 30), 60)
        self.assertEqual(engine.task_actual_seconds(task.id), 2 * 3600)

        landed = engine.timelog_set_day_total(task.id, DAY, 90)

        self.assertEqual(landed, 90)
        self.assertEqual(engine.task_actual_seconds(task.id), 90 * 60)
        self.assertEqual(len(engine.timelog_entries(task.id, DAY)), 1)

    def test_zero_clears_the_day(self) -> None:
        engine, _ = build()
        task = task_of(engine)
        engine.timelog_add(task.id, DAY, time(9, 0), 30)
        engine.timelog_set_day_total(task.id, DAY, 0)
        self.assertEqual(engine.task_actual_seconds(task.id), 0)
        self.assertEqual(engine.timelog_entries(task.id, DAY), [])

    def test_other_days_survive(self) -> None:
        """只重写那一天，别的日子的账不动。"""
        engine, clock = build(datetime(2026, 11, 21, 18, 0))
        task = task_of(engine)
        engine.timelog_add(task.id, date(2026, 11, 19), time(9, 0), 30)
        engine.timelog_add(task.id, date(2026, 11, 20), time(9, 0), 60)

        engine.timelog_set_day_total(task.id, date(2026, 11, 20), 20)

        self.assertEqual(engine.timelog_day_seconds(task.id, date(2026, 11, 19)), 30 * 60)
        self.assertEqual(engine.timelog_day_seconds(task.id, date(2026, 11, 20)), 20 * 60)

    def test_total_too_long_rejected(self) -> None:
        engine, _ = build()
        task = task_of(engine)
        with self.assertRaises(TimeLogError):
            engine.timelog_set_day_total(task.id, DAY, 25 * 60)

    def test_running_blocks_total(self) -> None:
        engine, clock = build(datetime(2026, 11, 20, 9, 0))
        task = task_of(engine)
        engine.start(task.id)
        clock.advance(minutes=5)
        with self.assertRaises(TimeLogError):
            engine.timelog_set_day_total(task.id, DAY, 30)


class InteractionTests(unittest.TestCase):
    def test_backfilled_task_can_be_completed_normally(self) -> None:
        """没入册的活：先建任务、补时间、再标完成，三步都走通。"""
        engine, _ = build()
        task = engine.add_task("临时被拉去救火", Quadrant.Q3, None, adhoc=True, day=DAY)
        engine.timelog_add(task.id, DAY, time(14, 0), 40)
        done = engine.complete_task(task.id)

        self.assertIs(done.status, TaskStatus.DONE)
        self.assertEqual(engine.task_actual_seconds(task.id), 40 * 60)
        stats = engine.daily_stats(DAY)
        self.assertEqual(stats.adhoc_seconds, 40 * 60)

    def test_paused_timer_still_counts_after_backfill(self) -> None:
        """暂停的任务再补一笔：两段相加，状态仍是暂停。"""
        engine, clock = build(datetime(2026, 11, 20, 9, 0))
        task = task_of(engine)
        engine.start(task.id)
        clock.advance(minutes=25)
        engine.pause()
        clock.advance(hours=2)
        engine.timelog_add(task.id, DAY, time(10, 0), 15)

        self.assertEqual(engine.task_actual_seconds(task.id), 40 * 60)
        self.assertIs(engine.get_task(task.id).status, TaskStatus.PAUSED)


if __name__ == "__main__":
    unittest.main()
