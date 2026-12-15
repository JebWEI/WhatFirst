"""任务池行为测试。

核心承诺：池子里的东西只被"接住"，一旦排进四象限，就当天的任务算，
而且原始信息（谁派的、哪个 OA 号）跟着走，能回查。
"""

from __future__ import annotations

import sys
import unittest
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.api import Engine, PoolError  # noqa: E402
from engine.domain.enums import Domain, PoolStatus, Quadrant, TaskStatus  # noqa: E402
from engine.ports.clock import FakeClock  # noqa: E402
from storage.memory_repository import InMemoryRepository  # noqa: E402

MORNING = datetime(2026, 11, 8, 9, 0)


def build(start: datetime = MORNING) -> tuple[Engine, FakeClock]:
    clock = FakeClock(start)
    return Engine(InMemoryRepository(), clock), clock


class PoolBasicsTests(unittest.TestCase):
    def test_new_item_is_waiting_and_keeps_fields(self) -> None:
        engine, _ = build()
        item = engine.pool_add(
            "某型号对标材料",
            content="下周给对比报告",
            project="某型号气动仿真",
            oa_no="OA-2026-1187",
            assigner="王总",
            candidate="小李",
        )
        self.assertIs(item.status, PoolStatus.WAITING)
        self.assertEqual(item.project_text, "某型号气动仿真 · OA-2026-1187")
        self.assertEqual(item.assigner, "王总")
        self.assertEqual(item.candidate, "小李")

    def test_empty_title_rejected(self) -> None:
        engine, _ = build()
        with self.assertRaises(PoolError):
            engine.pool_add("   ")

    def test_submitted_at_accepts_text_date_and_defaults_to_now(self) -> None:
        engine, _ = build()
        text = engine.pool_add("A", submitted_at="2026-11-05 14:30")
        self.assertEqual(text.submitted_at, datetime(2026, 11, 5, 14, 30))

        day_only = engine.pool_add("B", submitted_at="2026-11-04")
        self.assertEqual(day_only.submitted_at.date(), date(2026, 11, 4))

        fallback = engine.pool_add("C")
        self.assertEqual(fallback.submitted_at, MORNING)

    def test_bad_submitted_at_rejected(self) -> None:
        engine, _ = build()
        with self.assertRaises(PoolError):
            engine.pool_add("A", submitted_at="昨天下午")

    def test_update_only_allows_known_fields(self) -> None:
        engine, _ = build()
        item = engine.pool_add("A")
        engine.pool_update(item.id, content="补一句背景")
        self.assertEqual(engine.pool_get(item.id).content, "补一句背景")
        with self.assertRaises(PoolError):
            engine.pool_update(item.id, status="planned")  # 状态只能通过动作改

    def test_delete_removes_item(self) -> None:
        engine, _ = build()
        item = engine.pool_add("A")
        engine.pool_delete(item.id)
        self.assertIsNone(engine.pool_get(item.id))


class PoolPlanningTests(unittest.TestCase):
    def test_plan_into_creates_task_and_marks_planned(self) -> None:
        engine, _ = build()
        item = engine.pool_add("客户现场支持", project="某型号", oa_no="OA-1", assigner="王总")

        task = engine.pool_plan(
            item.id, Quadrant.Q3, day=date(2026, 11, 9), minutes=120, start_time="14:00"
        )
        self.assertEqual(task.title, "客户现场支持")
        self.assertEqual(task.day, date(2026, 11, 9))
        self.assertEqual(task.estimated_minutes, 120)
        self.assertEqual(task.start_time.strftime("%H:%M"), "14:00")
        self.assertIs(task.status, TaskStatus.PENDING)

        stored = engine.pool_get(item.id)
        self.assertIs(stored.status, PoolStatus.PLANNED)
        self.assertEqual(stored.planned_task_id, task.id)
        self.assertEqual(stored.planned_day, date(2026, 11, 9))

        # 任务真的出现在那天的看板上
        self.assertEqual([t.id for t in engine.list_tasks(date(2026, 11, 9))], [task.id])

    def test_plan_into_keeps_item_domain(self) -> None:
        engine, _ = build()
        item = engine.pool_add("预约体检", domain=Domain.LIFE)
        task = engine.pool_plan(item.id, Quadrant.Q2, day=date(2026, 11, 9))
        self.assertIs(task.domain, Domain.LIFE)

    def test_plan_into_can_override_title(self) -> None:
        engine, _ = build()
        item = engine.pool_add("旧标题")
        task = engine.pool_plan(item.id, Quadrant.Q2, title="排期时改的名字")
        self.assertEqual(task.title, "排期时改的名字")

    def test_archive_then_reopen(self) -> None:
        engine, _ = build()
        item = engine.pool_add("先不做了")
        archived = engine.pool_archive(item.id)
        self.assertIs(archived.status, PoolStatus.ARCHIVED)

        reopened = engine.pool_reopen(item.id)
        self.assertIs(reopened.status, PoolStatus.WAITING)
        self.assertIsNone(reopened.planned_task_id)

    def test_waiting_days_counts_only_while_waiting(self) -> None:
        engine, clock = build()
        item = engine.pool_add("压了几天", submitted_at="2026-11-05")
        self.assertEqual(engine.pool_get(item.id).waiting_days(clock.now().date()), 3)

        engine.pool_archive(item.id)
        self.assertEqual(engine.pool_get(item.id).waiting_days(clock.now().date()), 0)


class PoolQueryTests(unittest.TestCase):
    def test_waiting_items_sort_before_planned(self) -> None:
        engine, _ = build()
        early = engine.pool_add("早的", submitted_at="2026-11-01")
        engine.pool_plan(early.id, Quadrant.Q2, day=date(2026, 11, 8))
        engine.pool_add("新的", submitted_at="2026-11-07")

        titles = [i.title for i in engine.pool_list()]
        self.assertEqual(titles[0], "新的")     # 待安排优先
        self.assertEqual(titles[1], "早的")     # 已排期排后面

    def test_filter_by_status_and_domain(self) -> None:
        engine, _ = build()
        work = engine.pool_add("工作条", domain=Domain.WORK)
        engine.pool_add("生活条", domain=Domain.LIFE)
        engine.pool_archive(work.id)

        self.assertEqual(len(engine.pool_list(status=PoolStatus.ARCHIVED)), 1)
        self.assertEqual(len(engine.pool_list(domain=Domain.WORK)), 1)
        self.assertEqual(len(engine.pool_list(domain=Domain.LIFE)), 1)
        self.assertEqual(len(engine.pool_list(status=PoolStatus.WAITING)), 1)

    def test_keyword_searches_project_and_people(self) -> None:
        engine, _ = build()
        engine.pool_add("A", project="气动仿真", assigner="王总")
        engine.pool_add("B", content="资质文件更新", candidate="小李")

        self.assertEqual([i.title for i in engine.pool_list(keyword="气动")], ["A"])
        self.assertEqual([i.title for i in engine.pool_list(keyword="小李")], ["B"])
        self.assertEqual([i.title for i in engine.pool_list(keyword="王总")], ["A"])
        self.assertEqual(engine.pool_list(keyword="不存在的词"), [])

    def test_counts_report_waiting_and_oldest(self) -> None:
        engine, _ = build()
        engine.pool_add("三天前", submitted_at="2026-11-05")
        engine.pool_add("今天", submitted_at="2026-11-08")
        counts = engine.pool_counts()
        self.assertEqual(counts["total"], 2)
        self.assertEqual(counts["waiting"], 2)
        self.assertEqual(counts["oldest_waiting_days"], 3)


class PoolDoesNotPolluteBoardTests(unittest.TestCase):
    def test_pool_items_are_not_tasks(self) -> None:
        engine, _ = build()
        engine.pool_add("还没安排的活", submitted_at="2026-11-08")
        self.assertEqual(engine.list_tasks(date(2026, 11, 8)), [])
        self.assertEqual(engine.daily_stats(date(2026, 11, 8)).task_total, 0)
        self.assertEqual(engine.daily_stats(date(2026, 11, 8)).total_seconds, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
