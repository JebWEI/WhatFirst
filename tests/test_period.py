"""周期（日/周/月/年）与领域（工作/生活）的统计口径测试。

这两件事都容易"看起来对、其实差一天"，所以边界全部写死成断言：
周一为一周之首、月末按日历、闰年二月、跨年周、翻页不漂移。
"""

from __future__ import annotations

import sys
import unittest
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.api import Engine  # noqa: E402
from engine.domain.enums import Domain, Quadrant  # noqa: E402
from engine.domain.period import Period, range_of, shift_anchor  # noqa: E402
from engine.ports.clock import FakeClock  # noqa: E402
from storage.memory_repository import InMemoryRepository  # noqa: E402


def build(start: datetime = datetime(2026, 11, 2, 9, 0)) -> tuple[Engine, FakeClock]:
    clock = FakeClock(start)
    return Engine(InMemoryRepository(), clock), clock


class RangeTests(unittest.TestCase):
    def test_day_is_single_point(self) -> None:
        span = range_of(Period.DAY, date(2026, 11, 8))
        self.assertEqual((span.start, span.end), (date(2026, 11, 8), date(2026, 11, 8)))

    def test_week_starts_monday(self) -> None:
        # 2026-11-08 是周日，本周应为 11-02（周一）到 11-08
        span = range_of(Period.WEEK, date(2026, 11, 8))
        self.assertEqual(span.start, date(2026, 11, 2))
        self.assertEqual(span.end, date(2026, 11, 8))
        self.assertEqual(span.days, 7)

    def test_week_crossing_year_is_labelled_with_both_years(self) -> None:
        span = range_of(Period.WEEK, date(2027, 1, 1))  # 周五
        self.assertEqual(span.start, date(2026, 12, 28))
        self.assertIn("2026", span.label)
        self.assertIn("2027", span.label)

    def test_month_handles_31_and_30_days(self) -> None:
        self.assertEqual(range_of(Period.MONTH, date(2026, 11, 15)).end, date(2026, 11, 30))
        self.assertEqual(range_of(Period.MONTH, date(2026, 12, 1)).end, date(2026, 12, 31))

    def test_february_leap_year(self) -> None:
        self.assertEqual(range_of(Period.MONTH, date(2028, 2, 10)).end, date(2028, 2, 29))
        self.assertEqual(range_of(Period.MONTH, date(2026, 2, 10)).end, date(2026, 2, 28))

    def test_year_is_natural_year(self) -> None:
        span = range_of(Period.YEAR, date(2026, 7, 1))
        self.assertEqual((span.start, span.end), (date(2026, 1, 1), date(2026, 12, 31)))

    def test_shift_does_not_drift_on_month_end(self) -> None:
        # 31 号往下翻一个月不能跑到 12 月 1 号之后又变回 30 号这种漂移
        anchors = [date(2026, 1, 31), date(2026, 3, 31), date(2026, 5, 31)]
        for anchor in anchors:
            nxt = shift_anchor(Period.MONTH, anchor, 1)
            self.assertEqual(nxt.day, 1)
            back = shift_anchor(Period.MONTH, nxt, -1)
            self.assertEqual(back.day, 1)

    def test_shift_year_and_week(self) -> None:
        self.assertEqual(shift_anchor(Period.YEAR, date(2026, 6, 1), -1), date(2025, 1, 1))
        self.assertEqual(shift_anchor(Period.WEEK, date(2026, 11, 8), 1), date(2026, 11, 15))

    def test_caption_says_today_only_when_inside(self) -> None:
        today = date(2026, 11, 8)
        self.assertEqual(range_of(Period.DAY, today).caption(today), "今日投入")
        self.assertEqual(range_of(Period.DAY, date(2026, 11, 7)).caption(today), "当日投入")
        self.assertEqual(range_of(Period.WEEK, today).caption(today), "本周投入")
        self.assertEqual(
            range_of(Period.WEEK, date(2026, 10, 5)).caption(today), "该周投入"
        )


class PeriodStatsTests(unittest.TestCase):
    def test_week_total_merges_days(self) -> None:
        engine, clock = build()  # 2026-11-02 周一 09:00
        monday = engine.add_task("周一的活", Quadrant.Q2, 60)
        engine.start(monday.id)
        clock.advance(minutes=60)
        engine.stop()

        clock.advance(days=2)  # 周三 09:00
        wednesday = engine.add_task("周三的活", Quadrant.Q2, 40)
        engine.start(wednesday.id)
        clock.advance(minutes=40)
        engine.stop()

        day = engine.daily_stats(date(2026, 11, 4))
        week = engine.period_stats(Period.WEEK, date(2026, 11, 4))
        month = engine.period_stats(Period.MONTH, date(2026, 11, 4))
        year = engine.period_stats(Period.YEAR, date(2026, 11, 4))

        self.assertEqual(day.total_seconds, 40 * 60)
        self.assertEqual(week.total_seconds, 100 * 60)
        self.assertEqual(month.total_seconds, 100 * 60)
        self.assertEqual(year.total_seconds, 100 * 60)

    def test_last_week_is_not_counted_in_this_week(self) -> None:
        engine, clock = build(datetime(2026, 10, 26, 9, 0))  # 上一周的周一
        task = engine.add_task("上周的活", Quadrant.Q1, 30)
        engine.start(task.id)
        clock.advance(minutes=30)
        engine.stop()

        clock.set(datetime(2026, 11, 4, 9, 0))
        this_week = engine.period_stats(Period.WEEK, date(2026, 11, 4))
        self.assertEqual(this_week.total_seconds, 0)

    def test_month_view_spans_month_boundary_only_within_month(self) -> None:
        engine, clock = build(datetime(2026, 10, 31, 23, 30))
        task = engine.add_task("跨月熬夜", Quadrant.Q1, 60)
        engine.start(task.id)
        clock.advance(hours=1)  # 11-01 00:30
        engine.stop()

        october = engine.period_stats(Period.MONTH, date(2026, 10, 31))
        november = engine.period_stats(Period.MONTH, date(2026, 11, 1))
        self.assertEqual(october.total_seconds, 30 * 60)
        self.assertEqual(november.total_seconds, 30 * 60)

    def test_period_breakdown_sums_same_task_across_days(self) -> None:
        engine, clock = build()
        task = engine.add_task("连续两天的活", Quadrant.Q2, 120)
        engine.start(task.id)
        clock.advance(minutes=30)
        engine.pause()
        clock.advance(days=1)
        engine.resume()
        clock.advance(minutes=20)
        engine.stop()

        rows = engine.period_breakdown(Period.WEEK, date(2026, 11, 3))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["task_id"], task.id)
        self.assertEqual(rows[0]["actual_seconds"], 50 * 60)


class DomainTests(unittest.TestCase):
    def test_tasks_are_separated_by_domain(self) -> None:
        engine, _ = build()
        engine.add_task("写标书", Quadrant.Q1, 60, domain=Domain.WORK)
        engine.add_task("陪孩子", Quadrant.Q2, 60, domain=Domain.LIFE)

        self.assertEqual(len(engine.list_tasks(domain=Domain.WORK)), 1)
        self.assertEqual(len(engine.list_tasks(domain=Domain.LIFE)), 1)
        self.assertEqual(len(engine.list_tasks()), 2)

    def test_active_domain_becomes_default_for_new_tasks(self) -> None:
        engine, _ = build()
        engine.set_active_domain(Domain.LIFE)
        task = engine.add_task("买菜", Quadrant.Q4, 20)
        self.assertIs(task.domain, Domain.LIFE)

    def test_stats_and_next_task_respect_domain(self) -> None:
        engine, clock = build()
        work = engine.add_task("工作", Quadrant.Q1, 60, domain=Domain.WORK)
        life = engine.add_task("生活", Quadrant.Q2, 60, domain=Domain.LIFE)

        engine.start(work.id)
        clock.advance(minutes=30)
        engine.stop()
        engine.start(life.id)
        clock.advance(minutes=10)
        engine.stop()

        self.assertEqual(engine.daily_stats(domain=Domain.WORK).total_seconds, 30 * 60)
        self.assertEqual(engine.daily_stats(domain=Domain.LIFE).total_seconds, 10 * 60)
        self.assertEqual(engine.daily_stats().total_seconds, 40 * 60)

        # 上面两条都被 stop 标成完成，再放一条没开工的工作任务
        pending = engine.add_task("还没开工", Quadrant.Q3, 20, domain=Domain.WORK)
        nxt = engine.next_task(domain=Domain.WORK)
        self.assertIsNotNone(nxt)
        self.assertEqual(nxt.id, pending.id)
        self.assertIsNone(engine.next_task(domain=Domain.LIFE))

    def test_switching_task_to_other_domain_keeps_history(self) -> None:
        """事后改归属不改历史账：Session 存的是当时的快照。"""
        engine, clock = build()
        task = engine.add_task("先算工作", Quadrant.Q2, 60, domain=Domain.WORK)
        engine.start(task.id)
        clock.advance(minutes=30)
        engine.stop()

        engine.update_task(task.id, domain=Domain.LIFE)
        self.assertEqual(engine.daily_stats(domain=Domain.WORK).total_seconds, 30 * 60)
        self.assertEqual(engine.daily_stats(domain=Domain.LIFE).total_seconds, 0)

    def test_reminder_next_task_follows_active_domain(self) -> None:
        engine, clock = build()
        engine.add_task("公司的活", Quadrant.Q1, 30, domain=Domain.WORK)
        life = engine.add_task("家里的活", Quadrant.Q2, 30, domain=Domain.LIFE)

        engine.set_active_domain(Domain.LIFE)
        clock.advance(minutes=16)
        reminder = engine.poll_reminder()
        self.assertIsNotNone(reminder)
        self.assertEqual(reminder.task_id, life.id)


if __name__ == "__main__":
    unittest.main(verbosity=2)
