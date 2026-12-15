"""界面冒烟测试：把窗口渲染成 PNG，用于人工检查视觉。

运行：myenv/Scripts/python.exe tools/shot.py
产出：tools/shots/*.png
"""

from __future__ import annotations

import sys
from datetime import date, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PyQt5.QtCore import QTimer  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

from engine.api import Engine  # noqa: E402
from engine.domain.enums import Domain, Quadrant  # noqa: E402
from engine.domain.models import Reminder  # noqa: E402
from engine.domain.period import Period  # noqa: E402
from storage.db import REPORT_DIR  # noqa: E402
from storage.sqlite_repository import SqliteRepository  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.theme import QSS  # noqa: E402

OUT = Path(__file__).resolve().parent / "shots"
OUT.mkdir(exist_ok=True)


def seed_upcoming(engine: Engine) -> None:
    """给未来两天补几条排期任务，好让日期条有内容可看。"""
    today = engine.now().date()
    tomorrow = today + timedelta(days=1)
    if engine.list_tasks(tomorrow):
        return
    engine.add_task("周会材料准备", Quadrant.Q2, 45, day=tomorrow, start_time=time(9, 30))
    engine.add_task("季度目标复盘", Quadrant.Q2, 90, day=tomorrow, start_time=time(14, 0))
    engine.add_task("临时插单：客户回访", Quadrant.Q3, 20, day=tomorrow)
    engine.add_task("把标书审查 skill 收尾", Quadrant.Q2, 120, day=today + timedelta(days=3))


def seed_life(engine: Engine) -> None:
    """生活领域留两条，演示"两套四象限分开算"。"""
    if engine.list_tasks(domain=Domain.LIFE):
        return
    engine.add_task("陪孩子写作业", Quadrant.Q2, 60, domain=Domain.LIFE)
    engine.add_task("体检预约", Quadrant.Q1, 20, domain=Domain.LIFE)


def seed_pool(engine: Engine) -> None:
    if engine.pool_list():
        return
    engine.pool_add(
        "某型号仿真精度对标材料",
        content="客户要求下周给一版对比报告，含工况设置、误差曲线与结论；原始数据在共享盘。",
        project="某型号气动仿真",
        oa_no="OA-2026-1187",
        assigner="王总",
        candidate="小李",
        submitted_at=engine.now() - timedelta(days=4),
    )
    engine.pool_add(
        "投标资质文件更新",
        content="营业执照、体系证书、近三年业绩表要换新版，商务部催了两次。",
        project="2026 年度框架投标",
        oa_no="OA-2026-1203",
        assigner="商务部 张",
        submitted_at=engine.now() - timedelta(days=1, hours=3),
    )
    engine.pool_add(
        "部门月度复盘会材料",
        content="整理本月交付、延期、人力占用三张表，会上过一遍。",
        assigner="自己",
        candidate="组内轮值",
        submitted_at=engine.now() - timedelta(hours=5),
    )
    engine.pool_add(
        "报名行业仿真大会",
        content="早鸟票月底截止，看看有没有值得去的分论坛。",
        domain=Domain.LIFE,
        submitted_at=engine.now() - timedelta(days=2),
    )


def seed_plans(engine: Engine) -> None:
    """周/月/年各留几条规划，演示"日层执行、上层做规划"。"""
    today = engine.now().date()
    week = engine.period_range(Period.WEEK, today).start
    month = engine.period_range(Period.MONTH, today).start
    year = engine.period_range(Period.YEAR, today).start
    if engine.list_tasks(week, scope=Period.WEEK):
        return
    engine.add_task("标书终稿过内部评审", Quadrant.Q1, day=week, scope=Period.WEEK)
    engine.add_task("周五前交月度交付清单", Quadrant.Q1, day=week, scope=Period.WEEK)
    engine.add_task("把四象限周会固定下来", Quadrant.Q2, day=week, scope=Period.WEEK)
    engine.add_task("新人仿真流程带教", Quadrant.Q2, day=week, scope=Period.WEEK)
    engine.add_task("整理会议纪要归档规则", Quadrant.Q3, day=week, scope=Period.WEEK)

    engine.add_task("完成部门年度目标拆解", Quadrant.Q2, day=month, scope=Period.MONTH)
    engine.add_task("Q4 交付冲刺", Quadrant.Q1, day=month, scope=Period.MONTH)
    engine.add_task("把重复性报表做成模板", Quadrant.Q3, day=month, scope=Period.MONTH)

    engine.add_task("拿下两个型号项目", Quadrant.Q1, day=year, scope=Period.YEAR)
    engine.add_task("仿真规范体系落地", Quadrant.Q2, day=year, scope=Period.YEAR)
    engine.add_task("团队能力梯队建设", Quadrant.Q2, day=year, scope=Period.YEAR)


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyleSheet(QSS)

    # 用数据库副本，别把"正在计时"的状态写回真实数据
    import shutil

    from storage.db import DB_PATH

    temp_db = OUT / "_shot.db"
    shutil.copyfile(DB_PATH, temp_db)
    engine = Engine(SqliteRepository(temp_db), report_dir=REPORT_DIR)
    seed_upcoming(engine)
    seed_life(engine)
    seed_pool(engine)
    seed_plans(engine)

    window = MainWindow(engine)
    from engine.services.report_service import report_path

    today = engine.now()
    window.set_paths(str(REPORT_DIR.parent), report_path(REPORT_DIR, today.year, today.month).name)
    window.show()

    # 让一个任务进入计时，这样浮窗与焦点条都有内容
    tasks = engine.list_tasks()
    running = next((t for t in tasks if t.status.name in ("PENDING", "PAUSED")), None)
    if running is not None:
        engine.start(running.id)
        window.refresh_board()

    steps: list[tuple[str, object]] = []

    def add(name: str, action) -> None:
        steps.append((name, action))

    def run_next() -> None:
        if not steps:
            print("shots written to", OUT)
            app.quit()
            return
        name, action = steps.pop(0)
        try:
            action()
        except Exception as error:  # noqa: BLE001 - 截图脚本要能让后续步骤跑完
            print(f"  [skip] {name}: {error}")
        app.processEvents()
        window.grab().save(str(OUT / name))
        QTimer.singleShot(120, run_next)

    def shot_overlay() -> None:
        window.preview_overlay()
        app.processEvents()
        window.overlay.grab().save(str(OUT / "06-overlay.png"))

    def shot_toast() -> None:
        reminder = Reminder(
            kind="next",
            title="部门模板库搭建",
            quadrant=Quadrant.Q2,
            fired_at=window.engine.now(),
            task_id="demo",
            remaining_seconds=90 * 60,
            planned_minutes=90,
        )
        window.toast.show_reminder(reminder, 30)
        app.processEvents()
        QTimer.singleShot(150, capture_toast)

    def capture_toast() -> None:
        window.toast.grab().save(str(OUT / "07-toast.png"))
        window.toast.dismiss()
        window.overlay.hide()

    add("01-board.png", lambda: window.refresh_board())
    add("02-guide.png", lambda: window._toggle_guide(2))  # noqa: SLF001
    add("03-guide-off.png", lambda: window._toggle_guide(2))  # noqa: SLF001
    add("04-pool.png", lambda: window.switch_page(1))
    add("05-pool-all.png", lambda: window.pool_page.filter_buttons["all"].click())
    add("06-display.png", lambda: window.switch_page(2))
    add("07-stats-day.png", lambda: window.switch_page(3))
    add(
        "08-stats-week.png",
        lambda: window.stats_page.period_buttons[Period.WEEK].click(),
    )
    add(
        "09-stats-month.png",
        lambda: window.stats_page.period_buttons[Period.MONTH].click(),
    )
    add("10-settings.png", lambda: window.switch_page(4))
    add("11-life-board.png", lambda: (window.switch_page(0), window.set_domain(Domain.LIFE)))
    add("12-work-board.png", lambda: window.set_domain(Domain.WORK))
    add("13-tomorrow.png", lambda: window.set_view_day(window.engine.now().date() + timedelta(days=1)))
    add("14-overlay.png", shot_overlay)
    add("15-toast.png", shot_toast)

    dialog_holder: dict[str, object] = {}

    def grab_dialog(dialog) -> None:
        app.processEvents()
        dialog.grab().save(str(OUT / f"{dialog_holder['name']}"))

    def open_pool_dialog() -> None:
        from ui.pool import PoolDialog

        dialog = PoolDialog(window, domain=Domain.WORK)
        dialog.show()
        dialog_holder["name"] = "16-pool-dialog.png"
        QTimer.singleShot(150, lambda: grab_dialog(dialog))
        QTimer.singleShot(320, dialog.close)

    def open_task_dialog() -> None:
        from ui.main_window import TaskDialog

        dialog = TaskDialog(window, day=window.engine.now().date() + timedelta(days=2))
        dialog.show()
        dialog_holder["name"] = "17-task-dialog.png"
        QTimer.singleShot(150, lambda: grab_dialog(dialog))
        QTimer.singleShot(320, dialog.close)

    def open_calendar() -> None:
        from ui.main_window import DayPickerDialog

        today_date = window.engine.now().date()
        picker = DayPickerDialog(
            window.view_day,
            window.engine.task_counts(today_date, today_date + timedelta(days=30)),
            window,
        )
        picker.show()
        dialog_holder["name"] = "18-calendar.png"
        QTimer.singleShot(200, lambda: grab_dialog(picker))
        QTimer.singleShot(380, picker.close)

    add("16-pool-dialog.png", open_pool_dialog)
    add("17-task-dialog.png", open_task_dialog)
    add("18-calendar.png", open_calendar)

    add("19-week-plan.png", lambda: (window.set_view_day(window.engine.now().date()), window.set_scope(Period.WEEK)))
    add("20-month-plan.png", lambda: window.set_scope(Period.MONTH))
    add("21-year-plan.png", lambda: window.set_scope(Period.YEAR))

    def open_plan_dialog() -> None:
        from ui.main_window import TaskDialog

        dialog = TaskDialog(
            window, day=window.engine.now().date(), scope=Period.WEEK, domain=Domain.WORK
        )
        dialog.show()
        dialog_holder["name"] = "22-plan-dialog.png"
        QTimer.singleShot(150, lambda: grab_dialog(dialog))
        QTimer.singleShot(320, dialog.close)

    add("22-plan-dialog.png", open_plan_dialog)
    add("23-back-to-day.png", lambda: window.set_scope(Period.DAY))
    # 缩到最小尺寸，确认拖拽缩放把窗口拉小之后布局不塌
    add("24-min-size.png", lambda: window.resize(window.minimumSize()))

    QTimer.singleShot(400, run_next)
    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(main())
