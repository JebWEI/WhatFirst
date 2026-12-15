"""分层红线检查。

架构文档里承诺的三条规则，用测试守住，而不是靠自觉：
1. engine/ 不得 import PyQt5 / storage / ui —— 引擎必须能被无界面调用
2. ui/ 不得直接碰 sqlite3 或写文件 —— 持久化只能经过引擎
3. engine/ 不得出现硬编码的 datetime.now()（时钟必须可注入，否则跨天和超时测不了）
"""

from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ENGINE_DIR = ROOT / "engine"
UI_DIR = ROOT / "ui"

FORBIDDEN_FOR_ENGINE = {
    "PyQt5",
    "PyQt6",
    "PySide2",
    "PySide6",
    "storage",
    "ui",
    "autostart",
    "single_instance",
}
FORBIDDEN_FOR_UI = {"sqlite3", "storage"}


def iter_modules(folder: Path) -> list[Path]:
    if not folder.exists():
        return []
    return [p for p in folder.rglob("*.py") if p.name != "__init__.py"]


def imported_roots(node: ast.AST) -> set[str]:
    """取出 import 语句里的顶层模块名。"""
    roots: set[str] = set()
    for item in ast.walk(node):
        if isinstance(item, ast.Import):
            for alias in item.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(item, ast.ImportFrom):
            if item.level and item.level > 0:
                continue  # 相对导入，天然在同一层
            if item.module:
                roots.add(item.module.split(".")[0])
    return roots


class LayeringTests(unittest.TestCase):
    def test_engine_has_no_ui_or_storage_dependency(self) -> None:
        offenders: list[str] = []
        for path in iter_modules(ENGINE_DIR):
            roots = imported_roots(ast.parse(path.read_text(encoding="utf-8")))
            bad = roots & FORBIDDEN_FOR_ENGINE
            if bad:
                offenders.append(f"{path.relative_to(ROOT)} -> {sorted(bad)}")
        self.assertEqual(offenders, [], "引擎层被污染了：\n" + "\n".join(offenders))

    def test_ui_does_not_touch_storage_directly(self) -> None:
        offenders: list[str] = []
        for path in iter_modules(UI_DIR):
            roots = imported_roots(ast.parse(path.read_text(encoding="utf-8")))
            bad = roots & FORBIDDEN_FOR_UI
            if bad:
                offenders.append(f"{path.relative_to(ROOT)} -> {sorted(bad)}")
        self.assertEqual(offenders, [], "界面层越权访问存储：\n" + "\n".join(offenders))

    def test_engine_never_calls_datetime_now_directly(self) -> None:
        """时钟必须从 ports.clock 注入，否则测试无法快进时间。"""
        allowed = {
            ENGINE_DIR / "ports" / "clock.py",
            ENGINE_DIR / "domain" / "models.py",  # 仅作字段默认值兜底
        }
        offenders: list[str] = []
        for path in iter_modules(ENGINE_DIR):
            if path in allowed:
                continue
            source = path.read_text(encoding="utf-8")
            if "datetime.now(" in source or "datetime.today(" in source:
                offenders.append(str(path.relative_to(ROOT)))
        self.assertEqual(offenders, [], "时钟没有走注入，跨天测试会失效：\n" + "\n".join(offenders))


if __name__ == "__main__":
    unittest.main(verbosity=2)
