"""impl/contacts_db_impl.py -- JSONContactStore: JSON 文件存储的 ContactStore 实现。"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from datetime import datetime

from config import CONFIG
from interfaces import ContactStore
from models import Contact, Message, MessageType, SyncSource

MAX_MESSAGES = 500

_RELATIONSHIP_DEFAULTS = {
    "interest_level": "none",
    "relationship_stage": "new",
    "last_proactive_at": "",
    "proactive_interval_hours": 72,
    "platform": "instagram",
    "last_reminded_at": "",
}


def message_fingerprint(sender: str, content: str, timestamp_iso: str) -> str:
    """Generate content fingerprint for dedup.

    Exported for use by syncer modules.
    """
    ts_bucket = timestamp_iso[:16] if timestamp_iso else ""
    raw = f"{sender}|{content.strip()}|{ts_bucket}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class JSONContactStore(ContactStore):
    """JSON 文件存储实现。"""

    def __init__(self, db_path: str | None = None):
        self._db_path = db_path or CONFIG["contacts_db_path"]

    def _load(self) -> dict:
        if not os.path.exists(self._db_path):
            return {"contacts": {}}
        with open(self._db_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _save(self, db: dict) -> None:
        tmp_path = self._db_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(db, f, ensure_ascii=False, indent=2)
        os.rename(tmp_path, self._db_path)
        os.chmod(self._db_path, stat.S_IRUSR | stat.S_IWUSR)

    @staticmethod
    def _ensure_fields(contact: dict) -> dict:
        for key, default in _RELATIONSHIP_DEFAULTS.items():
            if key not in contact:
                contact[key] = default
        return contact

    def add_contact(self, username: str, display_name: str | None = None,
                    platform: str = "instagram", **kwargs) -> Contact:
        db = self._load()
        if username in db["contacts"]:
            return self._to_contact(db["contacts"][username])

        now = datetime.now().isoformat()
        contact = {
            "ig_username": username,
            "display_name": display_name or username,
            "nickname": kwargs.get("nickname", ""),
            "notes": kwargs.get("notes", ""),
            "tags": kwargs.get("tags", []),
            "category": kwargs.get("category", "friend"),
            "avatar_url": "",
            "created_at": now,
            "updated_at": now,
            "last_chat_at": "",
            "message_count": 0,
            "messages": [],
            "interest_level": "none",
            "relationship_stage": "new",
            "last_proactive_at": "",
            "proactive_interval_hours": 72,
            "platform": platform,
            "last_reminded_at": "",
        }
        db["contacts"][username] = contact
        self._save(db)
        return self._to_contact(contact)

    def get_contact(self, username: str, platform: str = "instagram") -> Contact | None:
        db = self._load()
        raw = db["contacts"].get(username)
        if raw:
            self._ensure_fields(raw)
            return self._to_contact(raw)
        return None

    def update_contact(self, username: str, platform: str = "instagram", **kwargs) -> Contact | None:
        db = self._load()
        if username not in db["contacts"]:
            return None
        contact = db["contacts"][username]
        self._ensure_fields(contact)
        for key in ("display_name", "nickname", "notes", "tags", "category", "avatar_url",
                     "interest_level", "relationship_stage", "last_proactive_at",
                     "proactive_interval_hours", "platform", "last_reminded_at",
                     "last_chat_at"):
            if key in kwargs:
                contact[key] = kwargs[key]
        contact["updated_at"] = datetime.now().isoformat()
        self._save(db)
        return self._to_contact(contact)

    def delete_contact(self, username: str, platform: str = "instagram") -> bool:
        db = self._load()
        if username in db["contacts"]:
            del db["contacts"][username]
            self._save(db)
            return True
        return False

    def list_contacts(self, category: str | None = None, tag: str | None = None,
                      platform: str | None = None) -> list[Contact]:
        db = self._load()
        results = []
        for c in db["contacts"].values():
            self._ensure_fields(c)
            if category and c.get("category") != category:
                continue
            if tag and tag not in c.get("tags", []):
                continue
            if platform and c.get("platform", "instagram") != platform:
                continue
            results.append(self._to_contact(c))
        return results

    def search_contacts(self, keyword: str) -> list[Contact]:
        db = self._load()
        keyword = keyword.lower()
        return [
            self._to_contact(c) for c in db["contacts"].values()
            if (keyword in c.get("ig_username", "").lower()
                or keyword in c.get("display_name", "").lower()
                or keyword in c.get("nickname", "").lower()
                or keyword in c.get("notes", "").lower())
        ]

    def contact_exists(self, username: str, platform: str = "instagram") -> bool:
        db = self._load()
        return username in db["contacts"]

    def add_message(
        self, username: str, sender: str, content: str,
        msg_type: str = "text", timestamp: str | None = None,
        sync_source: str = "inbox_preview", platform: str = "instagram",
    ) -> Message | None:
        db = self._load()
        if username not in db["contacts"]:
            self.add_contact(username, platform=platform)
            db = self._load()

        now = timestamp or datetime.now().isoformat()
        fp = message_fingerprint(sender, content, now)

        existing = db["contacts"][username].get("messages", [])
        existing_fps = {m.get("fingerprint", "") for m in existing[-200:]}
        if fp in existing_fps:
            return None

        message = {
            "id": fp,
            "sender": sender,
            "content": content,
            "type": msg_type,
            "timestamp": now,
            "fingerprint": fp,
            "sync_source": sync_source,
        }
        db["contacts"][username]["messages"].append(message)
        db["contacts"][username]["message_count"] = len(db["contacts"][username]["messages"])
        db["contacts"][username]["last_chat_at"] = now
        db["contacts"][username]["updated_at"] = now

        if len(db["contacts"][username]["messages"]) > MAX_MESSAGES:
            db["contacts"][username]["messages"] = db["contacts"][username]["messages"][-MAX_MESSAGES:]
            db["contacts"][username]["message_count"] = len(db["contacts"][username]["messages"])

        self._save(db)
        return self._to_message(message)

    def get_messages(self, username: str, limit: int = 50,
                     platform: str = "instagram") -> list[Message]:
        db = self._load()
        contact = db["contacts"].get(username)
        if not contact:
            return []
        return [self._to_message(raw) for raw in contact["messages"][-limit:]]

    def get_known_fingerprints(self, username: str, limit: int = 200,
                               platform: str = "instagram") -> set[str]:
        db = self._load()
        contact = db["contacts"].get(username)
        if not contact:
            return set()
        return {m.get("fingerprint", "") for m in contact.get("messages", [])[-limit:]} - {""}

    def get_latest_message(self, username: str,
                           platform: str = "instagram") -> Message | None:
        db = self._load()
        contact = db["contacts"].get(username)
        if not contact or not contact.get("messages"):
            return None
        return self._to_message(contact["messages"][-1])

    def get_due_contacts(self) -> list[Contact]:
        db = self._load()
        now = datetime.now()
        due = []

        for contact in db["contacts"].values():
            self._ensure_fields(contact)
            if contact.get("interest_level", "none") == "none":
                continue

            last_reminded = contact.get("last_reminded_at", "")
            if last_reminded:
                try:
                    if (now - datetime.fromisoformat(last_reminded)).total_seconds() < 1800:
                        continue
                except (ValueError, TypeError):
                    pass

            latest_contact_time = None
            for ts in (contact.get("last_proactive_at", ""), contact.get("last_chat_at", "")):
                if ts:
                    try:
                        t = datetime.fromisoformat(ts)
                        if latest_contact_time is None or t > latest_contact_time:
                            latest_contact_time = t
                    except (ValueError, TypeError):
                        pass

            if latest_contact_time is None:
                due.append(self._to_contact(contact))
                continue

            interval_hours = contact.get("proactive_interval_hours", 72)
            if (now - latest_contact_time).total_seconds() / 3600 >= interval_hours:
                due.append(self._to_contact(contact))

        return due

    def get_stats(self) -> dict:
        db = self._load()
        total_contacts = len(db["contacts"])
        total_messages = sum(c.get("message_count", 0) for c in db["contacts"].values())
        categories = {}
        for c in db["contacts"].values():
            cat = c.get("category", "unknown")
            categories[cat] = categories.get(cat, 0) + 1
        return {
            "total_contacts": total_contacts,
            "total_messages": total_messages,
            "categories": categories,
        }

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
