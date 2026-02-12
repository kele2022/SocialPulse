"""impl/relationship_impl.py -- DefaultRelationshipTracker: 关系追踪器实现。"""

from __future__ import annotations

from datetime import datetime

from interfaces import ContactStore, RelationshipTracker
from models import Contact, StageInfo

# 关系阶段定义（3级）
_STAGES = {
    "new": StageInfo(
        label="新认识", emoji="\u2728", interval_h=72,
        style="轻松有趣打开话题，展示自己有趣的一面，自然表达好感",
    ),
    "flirting": StageInfo(
        label="暧昧", emoji="\U0001f525", interval_h=48,
        style="推拉升温，制造悬念和情感共鸣，暗示约会",
    ),
    "dating": StageInfo(
        label="约会", emoji="\U0001f495", interval_h=24,
        style="亲密关心，创造线下见面机会，直球表达",
    ),
}


class DefaultRelationshipTracker(RelationshipTracker):
    """默认关系追踪器。"""

    def __init__(self, contacts: ContactStore):
        self._contacts = contacts

    async def get_due_contacts(self) -> list[Contact]:
        return self._contacts.get_due_contacts()

    def get_stage_info(self, stage: str) -> StageInfo:
        return _STAGES.get(stage, _STAGES["new"])

    def format_last_chat_ago(self, contact: Contact) -> str:
        last_chat = contact.last_chat_at
        if not last_chat:
            return "从未聊过"
        try:
            last_time = datetime.fromisoformat(last_chat)
            delta = datetime.now() - last_time
            hours = delta.total_seconds() / 3600
            if hours < 1:
                return "刚刚"
            elif hours < 24:
                return f"{int(hours)}小时前"
            else:
                return f"{int(hours / 24)}天前"
        except (ValueError, TypeError):
            return "未知"

    def get_time_context(self) -> str:
        now = datetime.now()
        weekday = now.weekday()
        hour = now.hour

        if weekday >= 5:
            period = "周末"
        elif weekday == 4 and hour >= 18:
            period = "周五晚上"
        else:
            period = "工作日"

        if 6 <= hour < 12:
            time_of_day = "早上"
        elif 12 <= hour < 14:
            time_of_day = "中午"
        elif 14 <= hour < 18:
            time_of_day = "下午"
        elif 18 <= hour < 22:
            time_of_day = "晚上"
        else:
            time_of_day = "深夜"

        return f"{period} {time_of_day}"
