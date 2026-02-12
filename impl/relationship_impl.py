"""impl/relationship_impl.py -- DefaultRelationshipTracker: 封装 relationship.py 为 RelationshipTracker ABC 实现。"""

from __future__ import annotations

import relationship as _rel
from interfaces import ContactStore, RelationshipTracker
from models import Contact, StageInfo


class DefaultRelationshipTracker(RelationshipTracker):
    """默认关系追踪器，委托 relationship.py。"""

    def __init__(self, contacts: ContactStore):
        self._contacts = contacts

    async def get_due_contacts(self) -> list[Contact]:
        return self._contacts.get_due_contacts()

    def get_stage_info(self, stage: str) -> StageInfo:
        raw = _rel.get_stage_info(stage)
        return StageInfo(
            label=raw["label"],
            emoji=raw["emoji"],
            interval_h=raw["interval_h"],
            style=raw["style"],
        )

    def format_last_chat_ago(self, contact: Contact) -> str:
        # 将 Contact dataclass 转为 dict（兼容旧 relationship.py API）
        contact_dict = {
            "last_chat_at": contact.last_chat_at,
            "display_name": contact.display_name,
            "ig_username": contact.username,
        }
        return _rel.format_last_chat_ago(contact_dict)

    def get_time_context(self) -> str:
        return _rel.get_time_context()
