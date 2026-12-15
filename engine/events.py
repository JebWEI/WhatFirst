"""极简同步事件总线。

引擎通过它通知界面"有变化"，界面订阅后刷新自己。
订阅者异常被吞掉并记日志，绝不因界面出错而破坏引擎状态。
"""

from __future__ import annotations

import logging
from typing import Any, Callable

Handler = Callable[[str, Any], None]

log = logging.getLogger(__name__)

# 事件主题
TASK_CHANGED = "task.changed"
POOL_CHANGED = "pool.changed"
TIMER_CHANGED = "timer.changed"
TIMELOG_CHANGED = "timelog.changed"
REMINDER_FIRED = "reminder.fired"
REPORT_UPDATED = "report.updated"


class EventBus:
    def __init__(self) -> None:
        self._handlers: list[Handler] = []

    def subscribe(self, handler: Handler) -> None:
        if handler not in self._handlers:
            self._handlers.append(handler)

    def unsubscribe(self, handler: Handler) -> None:
        if handler in self._handlers:
            self._handlers.remove(handler)

    def publish(self, topic: str, payload: Any = None) -> None:
        for handler in list(self._handlers):
            try:
                handler(topic, payload)
            except Exception:  # noqa: BLE001 - 界面层的锅不该炸到引擎
                log.exception("event handler failed on topic %s", topic)
