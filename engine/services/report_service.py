"""月度 Markdown 台账渲染。

规则：
- 每月一个文件：重要紧急四象限任务记录_2026-11.md
- 程序只重写 <!-- AUTO:START --> 与 <!-- AUTO:END --> 之间的内容
- 「我的复盘」里的手写文字永远不会被覆盖
- 同一天重复导出是幂等的

放在引擎层而不是存储层，是因为它本质是"求解器的输出结果"（像 CAE 的结果文件），
而且纯字符串渲染，不依赖数据库实现。
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from ..domain.enums import Quadrant, TaskStatus
from ..domain.models import DayStats
from ..domain.period import Period
from ..ports.repository import Repository
from .stats_service import StatsService, split_seconds_by_day

AUTO_START = "<!-- AUTO:START -->"
AUTO_END = "<!-- AUTO:END -->"
OVERVIEW_START = "<!-- OVERVIEW:START -->"
OVERVIEW_END = "<!-- OVERVIEW:END -->"

WEEKDAY = "一二三四五六日"

STATUS_TEXT = {
    TaskStatus.PENDING: "待办",
    TaskStatus.RUNNING: "进行中",
    TaskStatus.PAUSED: "中断",
    TaskStatus.DONE: "完成",
    TaskStatus.DROPPED: "放弃",
}


def report_path(folder: Path, year: int, month: int) -> Path:
    return folder / f"重要紧急四象限任务记录_{year}-{month:02d}.md"


def fmt_duration(seconds: int | float | None) -> str:
    if not seconds or seconds <= 0:
        return "-"
    minutes = int(seconds) // 60
    hours, mins = divmod(minutes, 60)
    return f"{hours}h{mins:02d}m" if hours else f"{mins}m"


def _fmt_delta(actual: int | None, estimated: int | None) -> str:
    if not estimated or estimated <= 0:
        return "-"
    if not actual:
        return "-"  # 还没开始做，谈不上偏差
    delta = actual - estimated
    if abs(delta) < 60:
        return "准"
    sign = "+" if delta > 0 else "-"
    return f"{sign}{fmt_duration(abs(delta))}"


class ReportService:
    def __init__(self, folder: Path, repo: Repository, stats: StatsService) -> None:
        self._folder = folder
        self._repo = repo
        self._stats = stats

    # ---------------- 对外 ----------------
    def update(self, day: date) -> Path:
        path = report_path(self._folder, day.year, day.month)
        path.parent.mkdir(parents=True, exist_ok=True)

        content = path.read_text(encoding="utf-8") if path.exists() else self._header(day)
        content = self._upsert_section(content, day)
        content = self._refresh_overview(content, day)
        path.write_text(content, encoding="utf-8")
        return path

    # ---------------- 渲染 ----------------
    def _header(self, day: date) -> str:
        return (
            f"# 重要紧急四象限任务记录 · {day.year}年{day.month}月\n"
            "\n"
            f"{OVERVIEW_START}\n{OVERVIEW_END}\n"
            "\n"
            "> 本文件由 WhatFirst 自动维护。只有 `AUTO` 标记之间的内容会被重写，\n"
            "> 你在「我的复盘」里写的东西永远保留。\n"
        )

    def _render_section(self, day: date, stats: DayStats) -> str:
        # 台账记的是当天实际干了什么，周/月/年规划条目只是锚点落在这天，不能混进表里
        tasks = [t for t in self._repo.list_tasks(day) if t.scope is Period.DAY]
        breakdown = {row["task_id"]: row["actual_seconds"] for row in self._stats.task_breakdown(day)}

        lines: list[str] = [
            f"## {day.isoformat()} 周{WEEKDAY[day.weekday()]}",
            AUTO_START,
            "",
            f"**概览** 实际 {fmt_duration(stats.total_seconds)} ｜ "
            f"预估 {fmt_duration(stats.estimated_seconds)} ｜ "
            f"完成 {stats.task_done}/{stats.task_total} ｜ "
            f"临时任务占 {stats.adhoc_ratio:.0f}%",
            "",
        ]

        if tasks:
            lines.append("| 象限 | 任务 | 预估 | 实际 | 偏差 | 状态 |")
            lines.append("|---|---|---|---|---|---|")
            for quad in Quadrant:
                group = sorted((t for t in tasks if t.quadrant is quad), key=lambda t: t.sort_order)
                for task in group:
                    actual = breakdown.get(task.id, 0)
                    est = (task.estimated_minutes or 0) * 60 or None
                    title = task.title + ("（临时）" if task.is_adhoc else "")
                    lines.append(
                        f"| {quad.code} | {title} | {fmt_duration(est)} | "
                        f"{fmt_duration(actual)} | {_fmt_delta(actual, est)} | "
                        f"{STATUS_TEXT[task.status]} |"
                    )
            lines.append("")

        lines.append(
            "**象限分布** "
            + " · ".join(f"{row.quadrant.code} {row.ratio:.0f}%" for row in stats.quadrants)
        )

        # 补录的时间单列一行：复盘时知道有多少是回忆出来的，比混在一起诚实
        manual = 0
        for session in self._repo.sessions_for_day(day):
            if not session.is_manual:
                continue
            manual += split_seconds_by_day(
                session.started_at, session.ended_at or session.started_at
            ).get(day, 0)
        if manual:
            lines.append(f"**补录** 其中 {fmt_duration(manual)} 为事后补记")

        over = [row for row in stats.quadrants if row.seconds > 0 and not row.in_target]
        if over:
            lines.append(
                "**偏离建议** "
                + " · ".join(
                    f"{row.quadrant.code} {row.ratio:.0f}%（建议 "
                    f"{row.target_low:.0f}-{row.target_high:.0f}%）"
                    for row in over
                )
            )

        lines.extend([AUTO_END, "", "### 我的复盘", "", ""])
        return "\n".join(lines)

    # ---------------- 幂等更新 ----------------
    def _upsert_section(self, content: str, day: date) -> str:
        stats = self._stats.daily(day)
        fresh = self._render_section(day, stats)
        marker = f"## {day.isoformat()} "

        blocks = re.split(r"(?m)^(?=## )", content)
        head, sections = blocks[0], blocks[1:]

        for index, section in enumerate(sections):
            if section.startswith(marker):
                sections[index] = self._merge(section, fresh)
                break
        else:
            sections.append(fresh)
            sections.sort(key=_sort_key)

        body = "".join(s.rstrip("\n") + "\n\n" for s in sections)
        return head.rstrip("\n") + "\n\n" + body

    def _merge(self, old: str, fresh: str) -> str:
        """只替换自动区，保留手写复盘。"""
        if "### 我的复盘" not in old:
            return fresh
        handwritten = "### 我的复盘" + old.split("### 我的复盘", 1)[1]
        return fresh.split("### 我的复盘")[0] + handwritten

    def _refresh_overview(self, content: str, day: date) -> str:
        stats = self._stats.month_total(day.year, day.month)
        block = "\n".join(
            [
                f"> 本月概览 ｜ 累计 {fmt_duration(stats.total_seconds)} ｜ "
                f"完成 {stats.task_done}/{stats.task_total}",
                ">",
                "> " + " · ".join(f"{r.quadrant.code} {r.ratio:.0f}%" for r in stats.quadrants),
            ]
        )
        return re.sub(
            rf"{re.escape(OVERVIEW_START)}.*?{re.escape(OVERVIEW_END)}",
            f"{OVERVIEW_START}\n{block}\n{OVERVIEW_END}",
            content,
            flags=re.DOTALL,
        )


def _sort_key(section: str) -> str:
    head = section[:10]
    return head if head[:4].isdigit() else "9999-99-99"
