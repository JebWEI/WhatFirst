"""提醒调度：改间隔 / 关开关 / 系统时间回拨时都不能乱弹。

这一组都是为了「用户觉得提醒太频繁」这个投诉写的 —— 每一条对应一种
会让它多弹一次的真实情况。
"""

from __future__ import annotations

import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.api import Engine  # noqa: E402
from engine.domain.enums import Quadrant  # noqa: E402
from engine.ports.clock import FakeClock  # noqa: E402
from storage.memory_repository import InMemoryRepository  # noqa: E402


def build(interval: int = 30) -> tuple[Engine, FakeClock]:
    clock = FakeClock(datetime(2026, 11, 20, 9, 0, 0))
    engine = Engine(InMemoryRepository(), clock)
    engine.add_task("写标书", Quadrant.Q1, 90, day=date(2026, 11, 20))
    engine.set_reminder_interval(interval)
    return engine, clock


def run_minutes(engine: Engine, clock: FakeClock, minutes: int) -> int:
    """每分钟 poll 一次，返回这期间弹了几次。"""
    hits = 0
    for _ in range(minutes):
        clock.advance(minutes=1)
        if engine.poll_reminder() is not None:
            hits += 1
    return hits


class ReminderScheduleTests(unittest.TestCase):
    def test_fires_once_per_interval(self) -> None:
        engine, clock = build(30)
        self.assertEqual(run_minutes(engine, clock, 89), 2)   # 第 30、60 分钟
        self.assertEqual(run_minutes(engine, clock, 30), 1)   # 第 90 分钟

    def test_changing_interval_does_not_fire_immediately(self) -> None:
        """把 60 调到 5，不能因为"上次弹是 20 分钟前"就立刻补一发。"""
        engine, clock = build(60)
        run_minutes(engine, clock, 20)
        engine.set_reminder_interval(5)
        self.assertIsNone(engine.poll_reminder())
        self.assertEqual(run_minutes(engine, clock, 4), 0)
        self.assertEqual(run_minutes(engine, clock, 1), 1)

    def test_same_interval_keeps_schedule(self) -> None:
        """重复设置同一个值（界面刷新会反复下发）不能重置计时。"""
        engine, clock = build(30)
        run_minutes(engine, clock, 20)
        engine.set_reminder_interval(30)
        self.assertEqual(run_minutes(engine, clock, 10), 1)

    def test_disabled_never_fires(self) -> None:
        engine, clock = build(30)
        engine.set_reminders_enabled(False)
        self.assertEqual(run_minutes(engine, clock, 180), 0)
        self.assertIsNone(engine.next_reminder_at())

    def test_reenable_starts_a_fresh_cycle(self) -> None:
        engine, clock = build(30)
        engine.set_reminders_enabled(False)
        run_minutes(engine, clock, 120)
        engine.set_reminders_enabled(True)
        self.assertEqual(run_minutes(engine, clock, 29), 0)
        self.assertEqual(run_minutes(engine, clock, 1), 1)

    def test_clock_jump_backwards_does_not_spam(self) -> None:
        """系统对时把时间往回拨 10 分钟，不能每 tick 都弹。"""
        engine, clock = build(30)
        run_minutes(engine, clock, 40)
        clock.set(clock.now() - timedelta(minutes=10))
        self.assertIsNone(engine.poll_reminder())
        self.assertEqual(run_minutes(engine, clock, 5), 0)

    def test_snooze_delays_exactly_the_snooze(self) -> None:
        engine, clock = build(30)
        engine.snooze_reminder(5)
        due = engine.next_reminder_at()
        self.assertEqual(due, clock.now() + timedelta(minutes=5))
        self.assertEqual(run_minutes(engine, clock, 4), 0)
        self.assertEqual(run_minutes(engine, clock, 1), 1)

    def test_next_due_is_readable_before_first_fire(self) -> None:
        engine, clock = build(45)
        self.assertEqual(engine.next_reminder_at(), clock.now() + timedelta(minutes=45))


if __name__ == "__main__":
    unittest.main(verbosity=2)
