"""impl/contacts_db_impl.py -- JSONContactStore: 封装 contacts_db.py 为 ContactStore ABC 实现。"""

from __future__ import annotations

import contacts_db as _db
from interfaces import ContactStore
from models import Contact, Message, MessageType, SyncSource


class JSONContactStore(ContactStore):
    """JSON 文件存储，委托 contacts_db.py 模块函数。"""

    def add_contact(self, username: str, display_name: str | None = None,
                    platform: str = "instagram", **kwargs) -> Contact:
        raw = _db.add_contact(username, display_name, **kwargs)
        return self._to_contact(raw)

    def get_contact(self, username: str, platform: str = "instagram") -> Contact | None:
        raw = _db.get_contact(username)
        return self._to_contact(raw) if raw else None

    def update_contact(self, username: str, platform: str = "instagram", **kwargs) -> Contact | None:
        raw = _db.update_contact(username, **kwargs)
        return self._to_contact(raw) if raw else None

    def delete_contact(self, username: str, platform: str = "instagram") -> bool:
        return _db.delete_contact(username)

    def list_contacts(self, category: str | None = None, tag: str | None = None,
                      platform: str | None = None) -> list[Contact]:
        raw_list = _db.list_contacts(category=category, tag=tag)
        results = []
        for raw in raw_list:
            if platform and raw.get("platform", "instagram") != platform:
                continue
            results.append(self._to_contact(raw))
        return results

    def search_contacts(self, keyword: str) -> list[Contact]:
        return [self._to_contact(raw) for raw in _db.search_contacts(keyword)]

    def contact_exists(self, username: str, platform: str = "instagram") -> bool:
        return _db.contact_exists(username)

    def add_message(
        self, username: str, sender: str, content: str,
        msg_type: str = "text", timestamp: str | None = None,
        sync_source: str = "inbox_preview", platform: str = "instagram",
    ) -> Message | None:
        raw = _db.add_message(username, sender, content, msg_type, timestamp, sync_source)
        return self._to_message(raw) if raw else None

    def get_messages(self, username: str, limit: int = 50,
                     platform: str = "instagram") -> list[Message]:
        raw_list = _db.get_messages(username, limit)
        return [self._to_message(raw) for raw in raw_list]

    def get_known_fingerprints(self, username: str, limit: int = 200,
                               platform: str = "instagram") -> set[str]:
        return _db.get_known_fingerprints(username, limit)

    def get_latest_message(self, username: str,
                           platform: str = "instagram") -> Message | None:
        raw = _db.get_latest_message(username)
        return self._to_message(raw) if raw else None

    def get_due_contacts(self) -> list[Contact]:
        return [self._to_contact(raw) for raw in _db.get_due_contacts()]

    def get_stats(self) -> dict:
        return _db.get_stats()

    @staticmethod
    def _to_contact(raw: dict) -> Contact:
        return Contact(
            username=raw.get("ig_username", raw.get("username", "")),
            display_name=raw.get("display_name", raw.get("ig_username", "")),
            nickname=raw.get("nickname", ""),
            notes=raw.get("notes", ""),
            tags=tuple(raw.get("tags", [])),
            category=raw.get("category", "friend"),
            avatar_url=raw.get("avatar_url", ""),
            platform=raw.get("platform", "instagram"),
            interest_level=raw.get("interest_level", "none"),
            relationship_stage=raw.get("relationship_stage", "new"),
            proactive_interval_hours=raw.get("proactive_interval_hours", 72),
            last_chat_at=raw.get("last_chat_at", ""),
            last_proactive_at=raw.get("last_proactive_at", ""),
            last_reminded_at=raw.get("last_reminded_at", ""),
            message_count=raw.get("message_count", 0),
            created_at=raw.get("created_at", ""),
            updated_at=raw.get("updated_at", ""),
        )

    @staticmethod
    def _to_message(raw: dict) -> Message:
        return Message(
            id=raw.get("id", ""),
            sender=raw.get("sender", ""),
            content=raw.get("content", ""),
            type=MessageType(raw.get("type", "text")),
            timestamp=raw.get("timestamp", ""),
            fingerprint=raw.get("fingerprint", ""),
            sync_source=SyncSource(raw.get("sync_source", "inbox_preview")),
        )
