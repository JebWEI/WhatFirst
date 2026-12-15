"""任务池：先接住，再判断。

领导的活常常是"先扔过来"，此刻还没法定象限、定耗时。硬塞进四象限只会把
看板弄脏；丢掉又真的会忘。所以中间加一层暂存：只记事实（谁派的、哪个项目、
什么 OA 号、想交给谁），等想清楚了再一次成四象限里的任务。

设计取舍：
- 池里条目不参与统计、不计时、不进提醒 —— 它不是今天的承诺。
- 转任务时把 task_id 回写到条目上，追溯"这条安排到哪天去了"。
"""

from __future__ import annotations

from datetime import date, datetime

from ..domain.enums import Domain, PoolStatus, Quadrant
from ..domain.models import PoolItem, Task
from ..events import POOL_CHANGED, EventBus
from ..ports.clock import Clock
from ..ports.repository import Repository
from .task_service import TaskService


class PoolError(ValueError):
    pass


EDITABLE = {
    "title",
    "content",
    "submitted_at",
    "project",
    "oa_no",
    "assigner",
    "candidate",
    "domain",
    "note",
}


def _parse_moment(value: object) -> datetime | None:
    """提交时间接受 datetime / date / "YYYY-MM-DD[ HH:MM]"，空值表示不记。"""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.replace(second=0, microsecond=0)
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    text = str(value).strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise PoolError(f"提交时间格式应为 YYYY-MM-DD 或 YYYY-MM-DD HH:MM，收到: {value}")


class PoolService:
    def __init__(
        self,
        repo: Repository,
        clock: Clock,
        events: EventBus,
        tasks: TaskService,
    ) -> None:
        self._repo = repo
        self._clock = clock
        self._events = events
        self._tasks = tasks

    # ---------------- 写 ----------------
    def add(
        self,
        title: str,
        content: str = "",
        submitted_at: object = None,
        project: str = "",
        oa_no: str = "",
        assigner: str = "",
        candidate: str = "",
        domain: Domain = Domain.WORK,
        note: str = "",
    ) -> PoolItem:
        title = (title or "").strip()
        if not title:
            raise PoolError("任务名称不能为空")
        now = self._clock.now()
        item = PoolItem(
            title=title,
            content=(content or "").strip(),
            submitted_at=_parse_moment(submitted_at) or now,
            project=(project or "").strip(),
            oa_no=(oa_no or "").strip(),
            assigner=(assigner or "").strip(),
            candidate=(candidate or "").strip(),
            domain=Domain.parse(domain),
            status=PoolStatus.WAITING,
            created_at=now,
            updated_at=now,
            note=(note or "").strip(),
        )
        self._repo.upsert_pool_item(item)
        self._emit(item)
        return item

    def update(self, item_id: str, **fields: object) -> PoolItem:
        item = self._require(item_id)
        for key, value in fields.items():
            if key not in EDITABLE:
                raise PoolError(f"不支持修改字段: {key}")
            if key == "title":
                text = str(value or "").strip()
                if not text:
                    raise PoolError("任务名称不能为空")
                item.title = text
            elif key == "domain":
                item.domain = Domain.parse(value)
            elif key == "submitted_at":
                item.submitted_at = _parse_moment(value) or item.submitted_at
            else:
                setattr(item, key, str(value or "").strip())
        item.updated_at = self._clock.now()
        self._repo.upsert_pool_item(item)
        self._emit(item)
        return item

    def archive(self, item_id: str) -> PoolItem:
        """不做了 / 不需要跟了。留在池里能翻账，不删。"""
        return self._set_status(item_id, PoolStatus.ARCHIVED)

    def reopen(self, item_id: str) -> PoolItem:
        item = self._require(item_id)
        item.status = PoolStatus.WAITING
        item.planned_task_id = None
        item.planned_day = None
        item.updated_at = self._clock.now()
        self._repo.upsert_pool_item(item)
        self._emit(item)
        return item

    def delete(self, item_id: str) -> None:
        self._repo.delete_pool_item(item_id)
        self._events.publish(POOL_CHANGED, {"deleted": item_id})

    def plan_into(
        self,
        item_id: str,
        quadrant: Quadrant,
        day: date | None = None,
        minutes: int | None = None,
        start_time: object = None,
        title: str | None = None,
        domain: Domain | None = None,
    ) -> Task:
        """把池里的一条排进某天某象限：生成任务 + 条目转「已排期」。"""
        item = self._require(item_id)
        task = self._tasks.add(
            title or item.title,
            Quadrant(int(quadrant)),
            minutes,
            day=day,
            start_time=start_time,
            domain=domain or item.domain,
        )
        item.status = PoolStatus.PLANNED
        item.planned_task_id = task.id
        item.planned_day = task.day
        item.updated_at = self._clock.now()
        self._repo.upsert_pool_item(item)
        self._emit(item)
        return task

    # ---------------- 读 ----------------
    def list(
        self,
        status: PoolStatus | str | None = None,
        domain: Domain | None = None,
        keyword: str = "",
    ) -> list[PoolItem]:
        """待安排排最前，同组按提交时间从新到旧 —— 最新扔过来的通常最要紧。"""
        items = self._repo.list_pool_items()
        if status is not None:
            wanted = PoolStatus(str(status))
            items = [i for i in items if i.status is wanted]
        if domain is not None:
            items = [i for i in items if i.domain is domain]
        text = keyword.strip().lower()
        if text:
            items = [i for i in items if text in _haystack(i)]
        order = {
            PoolStatus.WAITING: 0,
            PoolStatus.PLANNED: 1,
            PoolStatus.ARCHIVED: 2,
        }
        return sorted(items, key=lambda i: (order[i.status], -i.submitted_at.timestamp()))

    def get(self, item_id: str) -> PoolItem | None:
        return self._repo.get_pool_item(item_id)

    def counts(self, domain: Domain | None = None) -> dict[str, int]:
        """给侧栏/页面头部用的三个数。"""
        items = self.list(domain=domain)
        waiting = sum(1 for i in items if i.status is PoolStatus.WAITING)
        oldest = max(
            (i.waiting_days(self._clock.now().date()) for i in items if i.is_waiting),
            default=0,
        )
        return {
            "total": len(items),
            "waiting": waiting,
            "planned": sum(1 for i in items if i.status is PoolStatus.PLANNED),
            "archived": sum(1 for i in items if i.status is PoolStatus.ARCHIVED),
            "oldest_waiting_days": oldest,
        }

    # ---------------- 内部 ----------------
    def _require(self, item_id: str) -> PoolItem:
        item = self._repo.get_pool_item(item_id)
        if item is None:
            raise PoolError(f"任务池条目不存在: {item_id}")
        return item

    def _set_status(self, item_id: str, status: PoolStatus) -> PoolItem:
        item = self._require(item_id)
        item.status = status
        if status is not PoolStatus.PLANNED:
            item.planned_task_id = None
            item.planned_day = None
        item.updated_at = self._clock.now()
        self._repo.upsert_pool_item(item)
        self._emit(item)
        return item

    def _emit(self, item: PoolItem) -> None:
        self._events.publish(POOL_CHANGED, item)


def _haystack(item: PoolItem) -> str:
    return " ".join(
        [
            item.title,
            item.content,
            item.project,
            item.oa_no,
            item.assigner,
            item.candidate,
            item.note,
        ]
    ).lower()
