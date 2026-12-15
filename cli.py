"""WhatFirst 命令行旁路 —— 不启动界面也能记账、看账。

这就是"求解器"的无 GUI 入口：和界面共用同一个 Engine，走同一份数据库。
适合脚本批量导入、临时补记、或者验证引擎行为。

用法：
    python cli.py add "投标文件终稿校对" -q 1 -m 90
    python cli.py ls
    python cli.py start 1
    python cli.py stop
    python cli.py log 1 -m 90 -t 09:30      # 忘了开计时，事后补一笔
    python cli.py log 1 -m 120 --total      # 这天其实是两小时
    python cli.py stats
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timedelta

from engine.api import Engine, TimeLogError
from engine.domain.enums import Quadrant, TaskStatus
from storage.db import REPORT_DIR
from storage.sqlite_repository import SqliteRepository

# 命令行跨进程操作，心跳不会持续更新，所以放宽"崩溃判定"窗口
CLI_STALE_TIMEOUT = timedelta(hours=12)

STATUS_MARK = {
    TaskStatus.PENDING: "[ ]",
    TaskStatus.RUNNING: "[>]",
    TaskStatus.PAUSED: "[~]",
    TaskStatus.DONE: "[x]",
    TaskStatus.DROPPED: "[-]",
}


def _setup_stdout() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except Exception:  # noqa: BLE001
        pass


def build_engine() -> Engine:
    return Engine(SqliteRepository(), stale_timeout=CLI_STALE_TIMEOUT, report_dir=REPORT_DIR)


def fmt_minutes(seconds: int | float | None) -> str:
    if not seconds:
        return "0m"
    total = int(seconds) // 60
    hours, minutes = divmod(total, 60)
    return f"{hours}h{minutes:02d}m" if hours else f"{minutes}m"


def resolve(engine: Engine, token: str):
    """支持用列表序号（1 起）或任务 id 前几位。"""
    tasks = engine.list_tasks()
    if token.isdigit():
        index = int(token) - 1
        if 0 <= index < len(tasks):
            return tasks[index]
        raise SystemExit(f"序号超出范围：{token}（共 {len(tasks)} 个任务）")
    for task in tasks:
        if task.id == token or task.id.startswith(token):
            return task
    raise SystemExit(f"找不到任务：{token}")


# ---------------- 命令 ----------------
def cmd_add(args: argparse.Namespace) -> None:
    engine = build_engine()
    quadrant = Quadrant(args.quadrant)
    day = date.fromisoformat(args.date) if args.date else None
    task = engine.add_task(
        args.title, quadrant, args.minutes, adhoc=args.adhoc, day=day, start_time=args.at
    )
    when = task.day.isoformat()
    if task.start_time:
        when += f" {task.start_time.strftime('%H:%M')}"
    print(
        f"已加入 {quadrant.full_label}：{task.title}"
        f"（{when}" + (f" · 预计 {args.minutes}m）" if args.minutes else "）")
    )
    if args.start:
        state = engine.start(task.id)
        print(f"已开始计时，剩余 {fmt_minutes(state.remaining_seconds)}")


def cmd_ls(args: argparse.Namespace) -> None:
    engine = build_engine()
    day = date.fromisoformat(args.date) if args.date else engine.now().date()
    tasks = engine.list_tasks(day)

    print(f"\n{day.isoformat()}  共 {len(tasks)} 项\n")

    index = 0
    for quadrant in Quadrant:
        group = [t for t in tasks if t.quadrant is quadrant]
        guide = engine.guides()[int(quadrant) - 1]
        print(f"{quadrant.full_label}  ·  {guide.metaphor} · {guide.action} · 建议 {guide.target_text}")
        print("-" * 68)
        if not group:
            print("   （空）")
        for task in group:
            index += 1
            actual = engine.task_actual_seconds(task.id)
            est = f"预估 {task.estimated_minutes}m" if task.estimated_minutes else "预估 -"
            used = f"已用 {fmt_minutes(actual)}" if actual else "已用 0m"
            flag = " 〔临时〕" if task.is_adhoc else ""
            clock = f" {task.start_time.strftime('%H:%M')}" if task.start_time else ""
            print(f"  {index:>2}.{clock} {STATUS_MARK[task.status]} {task.title}{flag}    {est}  {used}")
        print()

    state = engine.timer_state()
    if state is not None:
        tail = "（已暂停）" if state.is_paused else ""
        print(f"当前：{state.title}  已用 {fmt_minutes(state.elapsed_seconds)}"
              f"  剩余 {fmt_minutes(state.remaining_seconds)}{tail}")
    print()


def cmd_start(args: argparse.Namespace) -> None:
    engine = build_engine()
    state = engine.start(resolve(engine, args.task).id)
    print(f"开始：{state.title}   剩余 {fmt_minutes(state.remaining_seconds)}")


def cmd_pause(_: argparse.Namespace) -> None:
    engine = build_engine()
    state = engine.pause()
    print("已暂停" if state else "当前没有在计时的任务")


def cmd_resume(_: argparse.Namespace) -> None:
    engine = build_engine()
    state = engine.resume()
    print(f"继续：{state.title}   已用 {fmt_minutes(state.elapsed_seconds)}" if state else "没有可继续的任务")


def cmd_stop(args: argparse.Namespace) -> None:
    engine = build_engine()
    session = engine.stop(completed=not args.abandon)
    if session is None:
        print("当前没有在计时的任务")
        return
    minutes = fmt_minutes(session.duration().total_seconds())
    print(f"已结算 {minutes}：{session.title_snapshot}" + ("" if args.abandon else "（标记完成）"))


def cmd_stats(_: argparse.Namespace) -> None:
    engine = build_engine()
    stats = engine.daily_stats()
    print(f"\n{stats.day.isoformat()}\n")
    print(f"  实际投入 {fmt_minutes(stats.total_seconds)}    预估 {fmt_minutes(stats.estimated_seconds)}")
    print(f"  完成 {stats.task_done}/{stats.task_total}    临时任务占用 {stats.adhoc_ratio:.0f}%")
    print()
    print(f"  {'象限':<14}{'实际':>6}{'占比':>8}{'建议':>12}{'偏差':>8}")
    for row in stats.quadrants:
        mark = "正常" if row.in_target else (f"{row.deviation:+.0f}" if row.seconds else "-")
        band = f"{row.target_low:.0f}-{row.target_high:.0f}%"
        print(
            f"  {row.quadrant.full_label:<14}"
            f"{fmt_minutes(row.seconds):>6}"
            f"{row.ratio:>7.0f}%"
            f"{band:>12}"
            f"{mark:>8}"
        )
    print()


def cmd_log(args: argparse.Namespace) -> None:
    """补录 / 校正当天的工时。忘了开计时的时候用。"""
    engine = build_engine()
    task = resolve(engine, args.task)
    day = date.fromisoformat(args.date) if args.date else engine.now().date()

    try:
        if args.total:
            landed = engine.timelog_set_day_total(task.id, day, args.minutes)
            print(f"已把这天改成 {fmt_minutes(landed * 60)}：{task.title}（{day.isoformat()}）")
            return
        entry = engine.timelog_add(task.id, day, args.at, args.minutes)
    except TimeLogError as error:
        raise SystemExit(f"补录失败：{error}") from error

    end = entry.ended_at.strftime("%H:%M") if entry.ended_at else "进行中"
    print(
        f"已补录 {fmt_minutes(entry.seconds)}：{task.title}"
        f"  {day.isoformat()} {entry.started_at:%H:%M}–{end}"
    )


def cmd_next(_: argparse.Namespace) -> None:
    engine = build_engine()
    task = engine.next_task()
    if task is None:
        print("四象限里没有待办任务了")
        return
    print(f"下一个：{task.title}   {task.quadrant.full_label}   预估 {task.estimated_minutes or '-'}m")


def cmd_guide(_: argparse.Namespace) -> None:
    for guide in build_engine().guides():
        print(f"\n{guide.quadrant.full_label}  ·  {guide.metaphor}")
        print(f"  建议：{guide.action}    占比 {guide.target_text}")
        print("  典型：" + " / ".join(guide.items))
    print()


def cmd_report(_: argparse.Namespace) -> None:
    engine = build_engine()
    path = engine.update_report()
    print(f"台账已更新：{path}")


# ---------------- 入口 ----------------
def main(argv: list[str] | None = None) -> None:
    _setup_stdout()
    parser = argparse.ArgumentParser(prog="whatfirst", description="WhatFirst 命令行旁路")
    sub = parser.add_subparsers(dest="command", required=True)

    p_add = sub.add_parser("add", help="添加任务")
    p_add.add_argument("title")
    p_add.add_argument("-q", "--quadrant", type=int, choices=[1, 2, 3, 4], default=2)
    p_add.add_argument("-m", "--minutes", type=int, default=None)
    p_add.add_argument("-d", "--date", default=None, help="排到哪天，YYYY-MM-DD，默认今天")
    p_add.add_argument("-t", "--at", default=None, help="几点开始，HH:MM，可省略")
    p_add.add_argument("--adhoc", action="store_true", help="标记为临时任务")
    p_add.add_argument("--start", action="store_true", help="添加后立刻开始")
    p_add.set_defaults(func=cmd_add)

    p_ls = sub.add_parser("ls", help="列出某天的任务")
    p_ls.add_argument("-d", "--date", default=None, help="YYYY-MM-DD，默认今天")
    p_ls.set_defaults(func=cmd_ls)
    sub.add_parser("next", help="下一个该做哪个").set_defaults(func=cmd_next)
    sub.add_parser("stats", help="今日统计").set_defaults(func=cmd_stats)
    sub.add_parser("guide", help="打印四象限提示").set_defaults(func=cmd_guide)
    sub.add_parser("report", help="重写当月 Markdown 台账").set_defaults(func=cmd_report)

    p_start = sub.add_parser("start", help="开始计时")
    p_start.add_argument("task")
    p_start.set_defaults(func=cmd_start)

    sub.add_parser("pause", help="暂停").set_defaults(func=cmd_pause)
    sub.add_parser("resume", help="继续").set_defaults(func=cmd_resume)

    p_stop = sub.add_parser("stop", help="结束并结算")
    p_stop.add_argument("--abandon", action="store_true", help="不算完成，退回待办")
    p_stop.set_defaults(func=cmd_stop)

    p_log = sub.add_parser("log", help="补录 / 校正工时")
    p_log.add_argument("task", help="任务序号或 id 前缀")
    p_log.add_argument("-m", "--minutes", type=int, required=True, help="做了多少分钟")
    p_log.add_argument("-t", "--at", default="09:00", help="开始时刻 HH:MM，默认 09:00")
    p_log.add_argument("-d", "--date", default=None, help="补到哪天，YYYY-MM-DD，默认今天")
    p_log.add_argument(
        "--total", action="store_true", help="把这天的总额改成这个数，而不是新增一笔"
    )
    p_log.set_defaults(func=cmd_log)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
