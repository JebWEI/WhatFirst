"""数据备份。

规则只有两条：
1. 每天第一次启动留一份（跨天就留，不重复留）；
2. 版本号变了先留一份「升级前」快照 —— 万一新版有 bug，能直接换回去。

用 sqlite 自己的 backup API，不用 copy：WAL 模式下还有 -wal/-shm 两个附属文件，
直接 copy 主库会漏掉最后那点还没合并的写入。backup() 会把它们一起搬干净。
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime
from pathlib import Path

KEEP_DAILY = 10          # 每日备份最多留 10 份，再老的自动清掉
VERSION_MARKER = ".app_version"


def _stamp(moment: datetime | None = None) -> str:
    return (moment or datetime.now()).strftime("%Y%m%d-%H%M%S")


def snapshot(db_path: Path | str, backup_dir: Path | str, tag: str) -> Path | None:
    """把主库完整复制成 backup_dir/tag.db。库不存在就返回 None。"""
    db = Path(db_path)
    if not db.exists():
        return None
    folder = Path(backup_dir)
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"{tag}.db"

    source = sqlite3.connect(str(db))
    try:
        target = sqlite3.connect(str(dest))
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()
    return dest


def prune(backup_dir: Path | str, keep: int = KEEP_DAILY) -> list[Path]:
    """只清自动生成的「每日-」备份，手动和升级前的都留着。"""
    folder = Path(backup_dir)
    if not folder.exists():
        return []
    dailies = sorted(
        folder.glob("每日-*.db"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    removed: list[Path] = []
    for path in dailies[keep:]:
        try:
            path.unlink()
            removed.append(path)
        except OSError:
            pass
    return removed


def maintain(
    db_path: Path | str,
    backup_dir: Path | str,
    version: str,
    today: date | None = None,
) -> list[str]:
    """启动时调用一次。返回可以显示给人看的说明，什么都没做就是空列表。"""
    db = Path(db_path)
    folder = Path(backup_dir)
    notes: list[str] = []
    marker = db.parent / VERSION_MARKER

    previous = marker.read_text(encoding="utf-8").strip() if marker.exists() else ""
    if db.exists() and previous != version:
        # 第一次装上备份机制时没有版本标记，这时候的库就是"升级前"的那个
        label = f"v{previous}" if previous else "旧版"
        dest = snapshot(db, folder, f"升级前-{label}-{_stamp()}")
        if dest is not None:
            notes.append(f"升级前已备份 {dest.name}")

    day = (today or date.today()).isoformat()
    if db.exists() and not (folder / f"每日-{day}.db").exists():
        dest = snapshot(db, folder, f"每日-{day}")
        if dest is not None:
            notes.append(f"已备份 {dest.name}")

    prune(folder)
    marker.write_text(version, encoding="utf-8")
    return notes
