"""日执行层 / 周月年规划层的隔离测试。

这里守的是两条线：
1. 规划条目的 day 只是"属于哪个周期"的锚点，不参与日视图、计时、统计、提醒；
2. 同一张表里两种东西不能串味 —— 周一既是某天的日任务、又是某周的锚点，
   查日任务时不能把周规划带出来，反之亦然。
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
from engine.domain.enums import Domain, Quadrant, TaskStatus  # noqa: E402
from engine.domain.period import Period  # noqa: E402
from engine.ports.clock import FakeClock  # noqa: E402
from engine.services.task_service import TaskError  # noqa: E402
from storage.memory_repository import InMemoryRepository  # noqa: E402


def build(start: datetime = datetime(2026, 11, 2, 9, 0)) -> tuple[Engine, FakeClock]:
    """2026-11-02 是周一，测周锚点最方便。"""
    clock = FakeClock(start)
    return Engine(InMemoryRepository(), clock), clock


class AnchorTests(unittest.TestCase):
    def test_week_plan_lands_on_monday(self) -> None:
        engine, _ = build()
        task = engine.add_task("标书定稿", Quadrant.Q1, day=date(2026, 11, 5), scope=Period.WEEK)
        self.assertEqual(task.day, date(2026, 11, 2))
        self.assertEqual(task.scope, Period.WEEK)
        self.assertTrue(task.is_plan)

    def test_month_and_year_plans_land_on_first_day(self) -> None:
        engine, _ = build()
        month = engine.add_task("月度复盘", Quadrant.Q2, day=date(2026, 11, 20), scope=Period.MONTH)
        year = engine.add_task("年度目标", Quadrant.Q2, day=date(2026, 7, 9), scope="year")
        self.assertEqual(month.day, date(2026, 11, 1))
        self.assertEqual(year.day, date(2026, 1, 1))

    def test_plan_drops_start_time(self) -> None:
        """规划层不计时，给了时刻也不该留下。"""
        engine, _ = build()
        task = engine.add_task(
            "本周要推进的事", Quadrant.Q2, day=date(2026, 11, 3), start_time="14:30", scope=Period.WEEK
        )
        self.assertIsNone(task.start_time)

    def test_day_task_keeps_its_own_day(self) -> None:
        engine, _ = build()
        task = engine.add_task("写周报", Quadrant.Q1, day=date(2026, 11, 5))
        self.assertEqual(task.day, date(2026, 11, 5))
        self.assertEqual(task.scope, Period.DAY)
        self.assertFalse(task.is_plan)


class IsolationTests(unittest.TestCase):
    def test_same_monday_holds_both_layers_without_mixing(self) -> None:
        engine, _ = build()
        daily = engine.add_task("周一站会", Quadrant.Q1, day=date(2026, 11, 2))
        weekly = engine.add_task("本周交付", Quadrant.Q1, day=date(2026, 11, 2), scope=Period.WEEK)

        day_titles = [t.title for t in engine.list_tasks(date(2026, 11, 2))]
        week_titles = [t.title for t in engine.list_tasks(date(2026, 11, 2), scope=Period.WEEK)]
        self.assertEqual(day_titles, ["周一站会"])
        self.assertEqual(week_titles, ["本周交付"])
        self.assertNotIn(weekly.id, [t.id for t in engine.list_tasks(date(2026, 11, 2))])
        self.assertNotIn(daily.id, [t.id for t in engine.list_tasks(date(2026, 11, 2), scope=Period.WEEK)])

    def test_week_view_reads_from_any_day_of_that_week(self) -> None:
        engine, _ = build()
        engine.add_task("本周交付", Quadrant.Q1, day=date(2026, 11, 2), scope=Period.WEEK)
        for day in (date(2026, 11, 2), date(2026, 11, 5), date(2026, 11, 8)):
            self.assertEqual(
                [t.title for t in engine.list_tasks(day, scope=Period.WEEK)], ["本周交付"]
            )

    def test_domain_stays_separate_on_plan_layer(self) -> None:
        engine, _ = build()
        engine.add_task("工作规划", Quadrant.Q2, day=date(2026, 11, 2), scope=Period.WEEK)
        engine.add_task(
            "生活规划", Quadrant.Q2, day=date(2026, 11, 2), scope=Period.WEEK, domain=Domain.LIFE
        )
        work = engine.list_tasks(date(2026, 11, 2), Domain.WORK, Period.WEEK)
        life = engine.list_tasks(date(2026, 11, 2), Domain.LIFE, Period.WEEK)
        self.assertEqual([t.title for t in work], ["工作规划"])
        self.assertEqual([t.title for t in life], ["生活规划"])

    def test_next_task_never_picks_a_plan(self) -> None:
        """规划不是拿来计时的，"下一个"只能从日任务里挑。"""
        engine, _ = build()
        engine.add_task("年度目标", Quadrant.Q1, day=date(2026, 11, 2), scope=Period.YEAR)
        self.assertIsNone(engine.next_task(day=date(2026, 11, 2)))

        daily = engine.add_task("周一站会", Quadrant.Q2, day=date(2026, 11, 2))
        picked = engine.next_task(day=date(2026, 11, 2))
        self.assertIsNotNone(picked)
        self.assertEqual(picked.id, daily.id)

    def test_daily_stats_ignores_plans(self) -> None:
        engine, _ = build()
        engine.add_task("周一站会", Quadrant.Q1, 30, day=date(2026, 11, 2))
        engine.add_task("本周交付", Quadrant.Q1, 600, day=date(2026, 11, 2), scope=Period.WEEK)
        engine.add_task("年度目标", Quadrant.Q1, 600, day=date(2026, 1, 1), scope=Period.YEAR)

        stats = engine.daily_stats(date(2026, 11, 2))
        self.assertEqual(stats.task_total, 1)
        self.assertEqual(stats.estimated_seconds, 30 * 60)

    def test_week_overview_counts_only_daily_tasks(self) -> None:
        engine, _ = build()
        engine.add_task("周一站会", Quadrant.Q1, 30, day=date(2026, 11, 2))
        engine.add_task("本周交付", Quadrant.Q1, day=date(2026, 11, 2), scope=Period.WEEK)
        rows = engine.week_overview(date(2026, 11, 2), 7)
        self.assertEqual(rows[0]["total"], 1)
        self.assertEqual(rows[0]["planned_minutes"], 30)


class PlanSummaryTests(unittest.TestCase):
    def test_execution_counts_only_daily_tasks_in_range(self) -> None:
        engine, _ = build()
        engine.add_task("周一站会", Quadrant.Q1, day=date(2026, 11, 2))
        engine.add_task("周二评审", Quadrant.Q2, day=date(2026, 11, 3))
        engine.add_task("下周的事", Quadrant.Q1, day=date(2026, 11, 9))
        engine.add_task("本周交付", Quadrant.Q1, day=date(2026, 11, 2), scope=Period.WEEK)

        summary = engine.plan_summary(Period.WEEK, date(2026, 11, 2))
        self.assertEqual(summary["total"], 1)
        self.assertEqual(summary["execution_total"], 2)   # 下周那条不算
        self.assertEqual(summary["execution"][Quadrant.Q1]["total"], 1)
        self.assertEqual(summary["execution"][Quadrant.Q2]["total"], 1)

    def test_month_summary_sees_whole_month(self) -> None:
        engine, _ = build()
        engine.add_task("月初的活", Quadrant.Q1, day=date(2026, 11, 1))
        engine.add_task("月末的活", Quadrant.Q1, day=date(2026, 11, 30))
        engine.add_task("12 月的活", Quadrant.Q1, day=date(2026, 12, 1))
        summary = engine.plan_summary(Period.MONTH, date(2026, 11, 15))
        self.assertEqual(summary["execution_total"], 2)

    def test_done_count_on_plan_layer(self) -> None:
        engine, _ = build()
        a = engine.add_task("已完成规划", Quadrant.Q1, day=date(2026, 11, 2), scope=Period.WEEK)
        engine.add_task("未完成规划", Quadrant.Q2, day=date(2026, 11, 2), scope=Period.WEEK)
        engine.complete_task(a.id)
        summary = engine.plan_summary(Period.WEEK, date(2026, 11, 2))
        self.assertEqual((summary["total"], summary["done"], summary["open"]), (2, 1, 1))


class DropToDayTests(unittest.TestCase):
    def test_plan_becomes_daily_task_and_keeps_original(self) -> None:
        engine, _ = build()
        plan = engine.add_task("标书定稿", Quadrant.Q1, day=date(2026, 11, 2), scope=Period.WEEK)

        child = engine.plan_to_day(plan.id, date(2026, 11, 4), minutes=90, start_time="14:00")
        self.assertEqual(child.title, "标书定稿")
        self.assertEqual(child.day, date(2026, 11, 4))
        self.assertEqual(child.scope, Period.DAY)
        self.assertEqual(child.estimated_minutes, 90)
        self.assertEqual(child.start_time, time(14, 0))
        self.assertEqual(child.quadrant, Quadrant.Q1)
        self.assertEqual(child.domain, Domain.WORK)

        # 规划本身保留、仍是待办，只回写最近一次落点
        remained = engine.list_tasks(date(2026, 11, 2), scope=Period.WEEK)
        self.assertEqual(len(remained), 1)
        self.assertEqual(remained[0].status, TaskStatus.PENDING)
        self.assertEqual(remained[0].planned_task_id, child.id)
        self.assertEqual(remained[0].planned_day, date(2026, 11, 4))

        # 落到日层后立刻能计时、能进统计
        self.assertEqual(engine.next_task(day=date(2026, 11, 4)).id, child.id)
        self.assertEqual(engine.daily_stats(date(2026, 11, 4)).task_total, 1)

    def test_can_split_one_plan_into_several_days(self) -> None:
        engine, _ = build()
        plan = engine.add_task("标书定稿", Quadrant.Q1, day=date(2026, 11, 2), scope=Period.WEEK)
        first = engine.plan_to_day(plan.id, date(2026, 11, 3))
        second = engine.plan_to_day(plan.id, date(2026, 11, 5))
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(len(engine.list_tasks(date(2026, 11, 3))), 1)
        self.assertEqual(len(engine.list_tasks(date(2026, 11, 5))), 1)
        self.assertEqual(engine.list_tasks(date(2026, 11, 2), scope=Period.WEEK)[0].planned_day, date(2026, 11, 5))

    def test_dropping_a_daily_task_is_rejected(self) -> None:
        engine, _ = build()
        daily = engine.add_task("写周报", Quadrant.Q1, day=date(2026, 11, 2))
        with self.assertRaises(TaskError):
            engine.plan_to_day(daily.id, date(2026, 11, 4))


class UpdateScopeTests(unittest.TestCase):
    def test_switching_scope_reanchors_and_clears_time(self) -> None:
        engine, _ = build()
        task = engine.add_task("写周报", Quadrant.Q1, day=date(2026, 11, 5), start_time="09:00")
        updated = engine.update_task(task.id, scope=Period.MONTH)
        self.assertEqual(updated.scope, Period.MONTH)
        self.assertEqual(updated.day, date(2026, 11, 1))
        self.assertIsNone(updated.start_time)

    def test_moving_day_keeps_scope_anchor(self) -> None:
        engine, _ = build()
        task = engine.add_task("本周交付", Quadrant.Q1, day=date(2026, 11, 2), scope=Period.WEEK)
        moved = engine.update_task(task.id, day=date(2026, 11, 6))
        self.assertEqual(moved.day, date(2026, 11, 2))   # 还在同一周

        next_week = engine.update_task(task.id, day=date(2026, 11, 11))
        self.assertEqual(next_week.day, date(2026, 11, 9))

    def test_carry_over_turns_plan_into_daily_task(self) -> None:
        """顺延只对日任务有意义；真顺延了也得降级成日任务，不能带着周 scope 混进日视图。"""
        engine, _ = build()
        task = engine.add_task("本周交付", Quadrant.Q1, day=date(2026, 11, 2), scope=Period.WEEK)
        moved = engine.carry_over(task.id)
        self.assertEqual(moved.scope, Period.DAY)
        self.assertEqual(moved.day, date(2026, 11, 2))


if __name__ == "__main__":
    unittest.main(verbosity=2)
