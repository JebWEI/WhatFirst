"""组合根：全项目唯一知道所有层的地方。

界面层不 import storage，存储层不 import ui —— 只有这里把它们接起来。
"""

from __future__ import annotations

import sys
from datetime import datetime

from autostart import HIDDEN_FLAG
from engine.api import Engine
from engine.services.report_service import report_path
from storage.backup import maintain, snapshot
from storage.db import BACKUP_DIR, DATA_DIR, DB_PATH, REPORT_DIR
from storage.sqlite_repository import SqliteRepository
from ui.app import run
from version import VERSION


def _backup_now() -> str:
    """设置页那个「立即备份」按钮落到这里。界面层不碰数据库。"""
    dest = snapshot(DB_PATH, BACKUP_DIR, f"手动-{datetime.now():%Y%m%d-%H%M%S}")
    if dest is None:
        return "还没有数据库文件，先记一条任务再备份"
    return f"已备份 {dest.name}"


def main() -> int:
    # 先备份再开库：这样"升级前快照"拿到的是上一个版本留下的原始数据
    notes = maintain(DB_PATH, BACKUP_DIR, VERSION)

    repo = SqliteRepository()
    engine = Engine(repo, report_dir=REPORT_DIR)

    now = engine.now()
    name = report_path(REPORT_DIR, now.year, now.month).name
    # 开机自启时不弹主窗，直接缩进托盘，免得一开机就被拦一道
    return run(
        engine,
        DATA_DIR,
        name,
        start_hidden=HIDDEN_FLAG in sys.argv,
        on_backup=_backup_now,
        startup_note=" · ".join(notes),
    )


if __name__ == "__main__":
    raise SystemExit(main())
