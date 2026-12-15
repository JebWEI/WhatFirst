"""WhatFirst 启动入口。打包时以此为入口。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bootstrap import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
