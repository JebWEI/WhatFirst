"""WhatFirst 引擎（求解器层）。零 UI 依赖。"""

from .api import Engine, EngineError, TaskError, TimerError

__all__ = ["Engine", "EngineError", "TaskError", "TimerError"]
