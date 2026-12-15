"""开机自启动的纯逻辑检查。

真写注册表的用例只用"肯定不存在的值名 + 关闭"这一种组合：它只会执行删除，
不会在用户机器上留下任何启动项。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import autostart  # noqa: E402

ABSENT = "WhatFirstDoNotExistForTest"


class LaunchCommandTests(unittest.TestCase):
    def test_source_run_points_to_pythonw_and_main(self) -> None:
        with mock.patch.object(sys, "frozen", False, create=True), mock.patch.object(
            sys, "executable", str(ROOT / "myenv" / "Scripts" / "python.exe")
        ):
            command = autostart.launch_command()
        self.assertTrue(command.startswith('"'))
        self.assertIn("main.py", command)
        self.assertTrue(command.endswith(autostart.HIDDEN_FLAG))

    def test_frozen_run_uses_exe_itself(self) -> None:
        exe = r"D:\Program Files\WhatFirst\WhatFirst.exe"
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(
            sys, "executable", exe
        ):
            self.assertEqual(autostart.launch_command(), f'"{exe}" {autostart.HIDDEN_FLAG}')

    def test_exe_path_is_quoted_even_with_spaces(self) -> None:
        exe = r"C:\Users\a b\Desktop\WhatFirst.exe"
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(
            sys, "executable", exe
        ):
            parsed = autostart._exe_of(autostart.launch_command())
        self.assertEqual(parsed, exe)

    def test_bare_command_without_quotes(self) -> None:
        self.assertEqual(autostart._exe_of("C:\\Tools\\app.exe --minimized"), "C:\\Tools\\app.exe")


@unittest.skipUnless(autostart.supported(), "只在 Windows 上有注册表")
class RegistryTests(unittest.TestCase):
    def test_absent_value_is_disabled(self) -> None:
        self.assertFalse(autostart.is_enabled(ABSENT))

    def test_disable_on_absent_value_is_harmless(self) -> None:
        self.assertTrue(autostart.set_enabled(False, ABSENT))
        self.assertIsNone(autostart.registered_command(ABSENT))


if __name__ == "__main__":
    unittest.main(verbosity=2)
