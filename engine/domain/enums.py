"""领域枚举。不依赖任何第三方库。"""

from __future__ import annotations

from enum import IntEnum, StrEnum


class Quadrant(IntEnum):
    """艾森豪威尔四象限。数值即排序优先级：Q1 最优先。"""

    Q1 = 1  # 重要且紧急 —— 碎石类，不得不做
    Q2 = 2  # 重要不紧急 —— 鹅卵石类，有计划地安排
    Q3 = 3  # 紧急不重要 —— 细沙类，授权或抽空
    Q4 = 4  # 不重要不紧急 —— 水类，可以不做

    @property
    def label(self) -> str:
        return {
            Quadrant.Q1: "重要且紧急",
            Quadrant.Q2: "重要不紧急",
            Quadrant.Q3: "紧急不重要",
            Quadrant.Q4: "不重要不紧急",
        }[self]

    @property
    def code(self) -> str:
        return f"Q{int(self)}"

    @property
    def full_label(self) -> str:
        return f"{self.code} {self.label}"


class TaskStatus(StrEnum):
    PENDING = "pending"    # 待办
    RUNNING = "running"    # 计时中
    PAUSED = "paused"      # 暂停
    DONE = "done"          # 完成
    DROPPED = "dropped"    # 放弃（不计入完成率分母）

    @property
    def is_open(self) -> bool:
        return self in (TaskStatus.PENDING, TaskStatus.RUNNING, TaskStatus.PAUSED)


class TaskSource(StrEnum):
    PLANNED = "planned"    # 提前规划的任务
    ADHOC = "adhoc"        # 临时插入的任务


class Domain(StrEnum):
    """任务归属。工作与生活各有一套四象限，统计也各算各的，互不污染。

    这两堆事的"重要"根本不是一个标准 —— 混在一张看板上，Q2 占比会变成
    一句没有意义的平均数。所以从一开始就分开，切换成本只有一次点击。
    """

    WORK = "work"
    LIFE = "life"

    @property
    def label(self) -> str:
        return "工作" if self is Domain.WORK else "生活"

    @property
    def hint(self) -> str:
        return "项目、会议、交付、汇报" if self is Domain.WORK else "家人、健康、学习、自己的事"

    @classmethod
    def parse(cls, value: object) -> Domain:
        if isinstance(value, Domain):
            return value
        try:
            return cls(str(value))
        except ValueError as error:
            raise ValueError(f"未知领域: {value}") from error


class PoolStatus(StrEnum):
    """任务池条目的去向。"""

    WAITING = "waiting"    # 收到了，还没决定怎么排
    PLANNED = "planned"    # 已经排进某天的四象限
    ARCHIVED = "archived"  # 不做了，或者不需要跟踪了

    @property
    def label(self) -> str:
        return {
            PoolStatus.WAITING: "待安排",
            PoolStatus.PLANNED: "已排期",
            PoolStatus.ARCHIVED: "已归档",
        }[self]
