"""单实例守卫：第二个实例必须被拦住。

以前两个实例能同时活着，各弹各的提醒，用户的感觉就是"提醒特别频繁"。
"""

from __future__ import annotations

import sys
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from single_instance import _Guard  # noqa: E402


class SingleInstanceTests(unittest.TestCase):
    def test_second_acquire_is_rejected(self) -> None:
        # 每个用例一个独立名字，免得互相干扰、也不在你机器上留任何东西
        name = f"Local\\WhatFirst_Test_{uuid.uuid4().hex}"
        first = _Guard()
        second = _Guard()
        try:
            self.assertTrue(first.acquire(name))
            self.assertTrue(first.acquired)
            self.assertFalse(second.acquire(name))
            self.assertFalse(second.acquired)
        finally:
            del first, second

    def test_different_names_do_not_collide(self) -> None:
        a = _Guard()
        b = _Guard()
        try:
            self.assertTrue(a.acquire(f"Local\\WhatFirst_Test_{uuid.uuid4().hex}"))
            self.assertTrue(b.acquire(f"Local\\WhatFirst_Test_{uuid.uuid4().hex}"))
        finally:
            del a, b


if __name__ == "__main__":
    unittest.main(verbosity=2)
