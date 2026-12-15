"""版本号。改这里一处，标题栏与 README 的修订记录就对得上。

规则（语义化版本）：
- 主版本：数据模型或使用方式不兼容（比如换存储、换交互范式）
- 次版本：加功能，老数据继续能用（加列不删列、旧库自动迁移）
- 修订号：只修 bug、只改文案与样式，功能不变
"""

from __future__ import annotations

__version__ = "1.5.0"
VERSION = __version__          # 给代码里 import VERSION 的地方用
VERSION_LABEL = f"v{__version__}"
