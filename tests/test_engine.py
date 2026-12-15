"""引擎行为测试。用 FakeClock 快进时间，不真实等待。

运行：myenv/Scripts/python.exe -m unittest discover -s tests -v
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
from engine.domain.enums import Quadrant, TaskStatus  # noqa: E402
from engine.domain.models import QuadrantStat  # noqa: E402
from engine.ports.clock import FakeClock  # noqa: E402
from engine.services.stats_service import split_seconds_by_day  # noqa: E402
from storage.memory_repository import InMemoryRepository  # noqa: E402

MORNING = datetime(2026, 11, 8, 9, 0, 0)


def build(start: datetime = MORNING) -> tuple[Engine, FakeClock, InMemoryRepository]:
    clock = FakeClock(start)
    repo = InMemoryRepository()
    return Engine(repo, clock), clock, repo


class TaskTests(unittest.TestCase):
    def test_add_task_lands_in_quadrant(self) -> None:
        engine, _, _ = build()
        task = engine.add_task("投标文件终稿校对", Quadrant.Q1, 90)

        buckets = engine.tasks_by_quadrant()
        self.assertEqual([t.id for t in buckets[Quadrant.Q1]], [task.id])
        self.assertEqual(buckets[Quadrant.Q2], [])
        self.assertEqual(task.estimated_minutes, 90)
        self.assertIs(task.status, TaskStatus.PENDING)

    def test_empty_title_rejected(self) -> None:
        engine, _, _ = build()
        with self.assertRaises(Exception):
            engine.add_task("   ", Quadrant.Q1)

    def test_negative_estimate_becomes_none(self) -> None:
        engine, _, _ = build()
        task = engine.add_task("随便记一下", Quadrant.Q4, -5)
        self.assertIsNone(task.estimated_minutes)

    def test_next_task_follows_quadrant_priority(self) -> None:
        engine, _, _ = build()
        engine.add_task("Q3 的事", Quadrant.Q3, 15)
        engine.add_task("Q2 的事", Quadrant.Q2, 60)
        q1 = engine.add_task("Q1 的事", Quadrant.Q1, 30)

        nxt = engine.next_task()
        self.assertIsNotNone(nxt)
        self.assertEqual(nxt.id, q1.id)

    def test_next_task_skips_done(self) -> None:
        engine, _, _ = build()
        first = engine.add_task("先做这个", Quadrant.Q1, 30)
        second = engine.add_task("再做这个", Quadrant.Q1, 30)
        engine.complete_task(first.id)

        nxt = engine.next_task()
        self.assertIsNotNone(nxt)
        self.assertEqual(nxt.id, second.id)


class TimerTests(unittest.TestCase):
    def test_start_creates_running_state(self) -> None:
        engine, clock, _ = build()
        task = engine.add_task("写标书", Quadrant.Q2, 60)

        state = engine.start(task.id)
        self.assertIsNotNone(state)
        self.assertEqual(state.task_id, task.id)
        self.assertEqual(state.elapsed_seconds, 0)
        self.assertFalse(state.is_paused)

        clock.advance(minutes=30)
        state = engine.timer_state()
        self.assertEqual(state.elapsed_seconds, 1800)
        self.assertEqual(state.remaining_seconds, 1800)
        self.assertFalse(state.is_overdue)

    def test_overdue_is_flagged(self) -> None:
        engine, clock, _ = build()
        task = engine.add_task("短任务", Quadrant.Q1, 25)
        engine.start(task.id)

        clock.advance(minutes=37)
        state = engine.timer_state()
        self.assertTrue(state.is_overdue)
        self.assertEqual(state.remaining_seconds, -12 * 60)

    def test_switching_settles_previous_task(self) -> None:
        engine, clock, _ = build()
        first = engine.add_task("任务 A", Quadrant.Q1, 30)
        second = engine.add_task("任务 B", Quadrant.Q2, 60)

        engine.start(first.id)
        clock.advance(minutes=10)
        engine.start(second.id)

        # 前一个任务被自动结算，且记为暂停（不是完成）
        stored = {t.id: t for t in engine.list_tasks()}
        self.assertIs(stored[first.id].status, TaskStatus.PAUSED)
        self.assertIs(stored[second.id].status, TaskStatus.RUNNING)

        # A 的已用时间被记录，不会因切换丢失
        self.assertEqual(engine.timer_state().task_id, second.id)
        breakdown = {row["task_id"]: row for row in engine.task_breakdown()}
        self.assertEqual(breakdown[first.id]["actual_seconds"], 600)

    def test_pause_then_resume_accumulates(self) -> None:
        engine, clock, _ = build()
        task = engine.add_task("长任务", Quadrant.Q2, 120)

        engine.start(task.id)
        clock.advance(minutes=20)
        engine.pause()
        clock.advance(minutes=30)  # 暂停期间不计时

        paused_state = engine.timer_state()
        self.assertTrue(paused_state.is_paused)
        self.assertEqual(paused_state.elapsed_seconds, 1200)

        engine.resume()
        clock.advance(minutes=15)
        self.assertEqual(engine.timer_state().elapsed_seconds, 1200 + 900)

    def test_stop_marks_done_and_keeps_session(self) -> None:
        engine, clock, _ = build()
        task = engine.add_task("做完它", Quadrant.Q1, 45)
        engine.start(task.id)
        clock.advance(minutes=50)

        session = engine.stop(completed=True)
        self.assertIsNotNone(session)
        self.assertIsNotNone(session.ended_at)
        self.assertIsNone(engine.timer_state())

        stored = {t.id: t for t in engine.list_tasks()}
        self.assertIs(stored[task.id].status, TaskStatus.DONE)
        self.assertIsNotNone(stored[task.id].completed_at)

    def test_crash_recovery_truncates_to_heartbeat(self) -> None:
        clock = FakeClock(MORNING)
        repo = InMemoryRepository()
        engine = Engine(repo, clock)
        task = engine.add_task("会崩溃的任务", Quadrant.Q2, 60)
        engine.start(task.id)
        clock.advance(minutes=5)
        engine.heartbeat()  # 最后一次心跳落在 09:05

        # 模拟：进程死掉，8 小时后重启
        clock.advance(hours=8)
        revived = Engine(repo, clock)

        self.assertIsNone(revived.timer_state())
        self.assertIsNone(repo.open_session())

        row = revived.task_breakdown()[0]
        # 只算到最后心跳（5 分钟），而不是 8 小时
        self.assertEqual(row["actual_seconds"], 5 * 60)


class StatsTests(unittest.TestCase):
    def test_quadrant_ratio(self) -> None:
        engine, clock, _ = build()
        q1 = engine.add_task("救火", Quadrant.Q1, 30)
        q2 = engine.add_task("建设", Quadrant.Q2, 90)

        engine.start(q1.id)
        clock.advance(minutes=30)
        engine.stop()
        engine.start(q2.id)
        clock.advance(minutes=90)
        engine.stop()

        stats = engine.daily_stats()
        self.assertEqual(stats.total_seconds, 120 * 60)
        by_q = {row.quadrant: row for row in stats.quadrants}
        self.assertAlmostEqual(by_q[Quadrant.Q1].ratio, 25.0, places=1)
        self.assertAlmostEqual(by_q[Quadrant.Q2].ratio, 75.0, places=1)
        self.assertTrue(by_q[Quadrant.Q1].in_target)   # 25% 正好压在建议上限
        self.assertTrue(by_q[Quadrant.Q2].in_target)   # 75% 落在 65-80 中段

    def test_deviation_sign_tells_over_or_under(self) -> None:
        over = QuadrantStat(Quadrant.Q1, 600, 45.0, 20, 25)
        self.assertFalse(over.in_target)
        self.assertGreater(over.deviation, 0)   # 超支

        under = QuadrantStat(Quadrant.Q2, 600, 41.0, 65, 80)
        self.assertFalse(under.in_target)
        self.assertLess(under.deviation, 0)     # 不足

    def test_cross_midnight_split(self) -> None:
        engine, clock, _ = build(datetime(2026, 11, 8, 23, 30))
        task = engine.add_task("熬夜赶工", Quadrant.Q1, 120)
        engine.start(task.id)
        clock.advance(hours=1)  # 到次日 00:30
        engine.stop()

        day1 = engine.daily_stats(date(2026, 11, 8))
        day2 = engine.daily_stats(date(2026, 11, 9))
        self.assertEqual(day1.total_seconds, 30 * 60)
        self.assertEqual(day2.total_seconds, 30 * 60)

    def test_split_helper_handles_multi_day(self) -> None:
        start = datetime(2026, 11, 8, 22, 0)
        end = datetime(2026, 11, 10, 2, 0)
        parts = split_seconds_by_day(start, end)
        self.assertEqual(parts[date(2026, 11, 8)], 2 * 3600)
        self.assertEqual(parts[date(2026, 11, 9)], 24 * 3600)
        self.assertEqual(parts[date(2026, 11, 10)], 2 * 3600)

    def test_adhoc_ratio(self) -> None:
        engine, clock, _ = build()
        planned = engine.add_task("计划内", Quadrant.Q2, 60)
        adhoc = engine.add_task("老板插的活", Quadrant.Q1, 30, adhoc=True)

        engine.start(planned.id)
        clock.advance(minutes=60)
        engine.stop()
        engine.start(adhoc.id)
        clock.advance(minutes=20)
        engine.stop()

        stats = engine.daily_stats()
        self.assertEqual(stats.adhoc_seconds, 20 * 60)
        self.assertAlmostEqual(stats.adhoc_ratio, 25.0, places=1)

    def test_completion_rate_excludes_dropped(self) -> None:
        engine, _, _ = build()
        a = engine.add_task("A", Quadrant.Q1, 10)
        b = engine.add_task("B", Quadrant.Q1, 10)
        engine.add_task("C", Quadrant.Q2, 10)

        engine.complete_task(a.id)
        engine.drop_task(b.id)

        stats = engine.daily_stats()
        self.assertEqual(stats.task_total, 3)
        self.assertEqual(stats.task_done, 1)
        self.assertEqual(stats.task_dropped, 1)
        self.assertAlmostEqual(stats.completion_rate, 50.0, places=1)


class ReminderTests(unittest.TestCase):
    def test_no_reminder_before_interval(self) -> None:
        engine, clock, _ = build()
        clock.advance(minutes=10)
        self.assertIsNone(engine.poll_reminder())

    def test_reminder_after_interval_points_to_next_task(self) -> None:
        engine, clock, _ = build()
        task = engine.add_task("该做的事", Quadrant.Q2, 60)

        clock.advance(minutes=16)
        reminder = engine.poll_reminder()
        self.assertIsNotNone(reminder)
        self.assertEqual(reminder.kind, "next")
        self.assertEqual(reminder.task_id, task.id)
        self.assertEqual(reminder.remaining_seconds, 3600)

    def test_reminder_reports_current_task_remaining(self) -> None:
        engine, clock, _ = build()
        task = engine.add_task("正在做的事", Quadrant.Q1, 60)
        engine.start(task.id)
        clock.advance(minutes=20)

        reminder = engine.poll_reminder()
        self.assertIsNotNone(reminder)
        self.assertEqual(reminder.kind, "current")
        self.assertEqual(reminder.remaining_seconds, 40 * 60)

    def test_interval_is_respected_after_fire(self) -> None:
        engine, clock, _ = build()
        engine.add_task("任务", Quadrant.Q2, 60)

        clock.advance(minutes=16)
        self.assertIsNotNone(engine.poll_reminder())
        clock.advance(minutes=5)
        self.assertIsNone(engine.poll_reminder())


class ScheduleTests(unittest.TestCase):
    """排期：任务可以落在别的日子，也可以指定几点开始。"""

    def test_task_can_be_planned_for_another_day(self) -> None:
        engine, _, _ = build()  # 今天是 2026-11-08
        tomorrow = date(2026, 11, 9)
        task = engine.add_task("明天的评审会准备", Quadrant.Q2, 60, day=tomorrow)

        self.assertEqual(task.day, tomorrow)
        self.assertEqual(engine.list_tasks(), [])            # 今天看不到
        self.assertEqual([t.id for t in engine.list_tasks(tomorrow)], [task.id])

    def test_start_time_sorts_before_unscheduled(self) -> None:
        engine, _, _ = build()
        late = engine.add_task("下午的事", Quadrant.Q2, 30, start_time="15:00")
        early = engine.add_task("早上的事", Quadrant.Q2, 30, start_time="09:00")
        engine.add_task("随时做的事", Quadrant.Q2, 30)

        order = [t.id for t in engine.list_tasks()]
        self.assertEqual(order, [early.id, late.id, order[2]])

    def test_next_task_follows_clock_within_quadrant(self) -> None:
        engine, _, _ = build()
        first = engine.add_task("九点", Quadrant.Q2, 30, start_time="09:00")
        engine.add_task("十点", Quadrant.Q2, 30, start_time="10:00")

        self.assertEqual(engine.next_task().id, first.id)

    def test_due_minutes_only_after_start_time(self) -> None:
        engine, clock, _ = build()  # 09:00
        task = engine.add_task("十点才开始", Quadrant.Q2, 30, start_time="10:00")

        self.assertIsNone(task.due_minutes(clock.now()))

        clock.advance(hours=2)  # 11:00
        fresh = engine.list_tasks()[0]
        self.assertEqual(fresh.due_minutes(clock.now()), 60)

    def test_reschedule_moves_task_to_today(self) -> None:
        engine, _, _ = build()
        task = engine.add_task("拖了两天", Quadrant.Q1, 20, day=date(2026, 11, 6))
        engine.carry_over(task.id)

        self.assertEqual(engine.list_tasks()[0].day, date(2026, 11, 8))
        self.assertEqual(engine.list_tasks(date(2026, 11, 6)), [])

    def test_overview_counts_open_tasks(self) -> None:
        engine, _, _ = build()
        engine.add_task("今天", Quadrant.Q1, 30)
        engine.add_task("明天", Quadrant.Q2, 60, day=date(2026, 11, 9))
        done = engine.add_task("今天做完", Quadrant.Q2, 15)
        engine.complete_task(done.id)

        rows = engine.week_overview(days=3)
        self.assertEqual(rows[0]["total"], 2)
        self.assertEqual(rows[0]["open"], 1)
        self.assertEqual(rows[0]["done"], 1)
        self.assertEqual(rows[1]["total"], 1)
        self.assertEqual(rows[1]["open_minutes"], 60)
        self.assertEqual(rows[2]["total"], 0)

    def test_bad_time_rejected(self) -> None:
        engine, _, _ = build()
        with self.assertRaises(Exception):
            engine.add_task("时间写错", Quadrant.Q2, 30, start_time="25:99")


if __name__ == "__main__":
    unittest.main(verbosity=2)
