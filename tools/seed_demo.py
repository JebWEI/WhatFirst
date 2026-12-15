"""生成一天的演示数据，用来验证统计口径与界面效果。

用假时钟走完整流程，产生真实的时间区间记录。
想清空重来：删掉 data/whatfirst.db 即可。

运行：myenv/Scripts/python.exe tools/seed_demo.py
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.api import Engine  # noqa: E402
from engine.domain.enums import Quadrant  # noqa: E402
from engine.ports.clock import FakeClock  # noqa: E402
from storage.sqlite_repository import SqliteRepository  # noqa: E402

PLAN = [
    # (标题, 象限, 预估分钟, 实际分钟, 是否临时)
    ("投标文件终稿校对", Quadrant.Q1, 90, 112, False),
    ("标书审查 skill 细化", Quadrant.Q2, 120, 108, False),
    ("帮同事查一个报错", Quadrant.Q3, 15, 28, True),
    ("整理 CAE 竞品对比", Quadrant.Q2, 45, 45, False),
    ("周报提交", Quadrant.Q1, 20, 26, True),
    ("刷行业新闻", Quadrant.Q4, 20, 18, False),
]


def main() -> None:
    clock = FakeClock(datetime(2026, 11, 8, 9, 0))
    engine = Engine(SqliteRepository(), clock)

    for title, quadrant, estimate, actual, adhoc in PLAN:
        task = engine.add_task(title, quadrant, estimate, adhoc=adhoc)
        engine.start(task.id)
        clock.advance(minutes=actual)
        engine.stop(completed=True)
        clock.advance(minutes=12)  # 任务之间的间隙，不计入工时

    # 留两个待办，让"下一个"有东西可推
    engine.add_task("部门模板库搭建", Quadrant.Q2, 90)
    engine.add_task("学习 Qt 布局系统", Quadrant.Q2, 60)
    engine.add_task("会议室预定", Quadrant.Q3, 5)

    # 未来几天的排期，让"日期条"不是一排空
    today = clock.now().date()
    engine.add_task("周会材料准备", Quadrant.Q2, 45, day=today + timedelta(days=1), start_time="09:30")
    engine.add_task("季度目标复盘", Quadrant.Q2, 90, day=today + timedelta(days=1), start_time="14:00")
    engine.add_task("客户回访", Quadrant.Q3, 20, day=today + timedelta(days=1))
    engine.add_task("标书审查 skill 收尾", Quadrant.Q2, 120, day=today + timedelta(days=3))

    stats = engine.daily_stats()
    print(f"演示数据已写入 {stats.day}")
    print(f"  实际投入 {stats.total_seconds // 60} 分钟 / 预估 {stats.estimated_seconds // 60} 分钟")
    print(f"  完成 {stats.task_done}/{stats.task_total}，会话 {stats.session_count} 段")
    for row in stats.quadrants:
        print(f"  {row.quadrant.full_label}: {row.ratio:.1f}%  建议 {row.target_low:.0f}-{row.target_high:.0f}%")


if __name__ == "__main__":
    main()
