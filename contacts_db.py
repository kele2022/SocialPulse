#!/usr/bin/env python3
"""Instagram 联系人数据库 - JSON 文件存储"""

import hashlib
import json
import os
import stat
import uuid
from datetime import datetime


def message_fingerprint(sender: str, content: str, timestamp_iso: str) -> str:
    """Generate content fingerprint for dedup.

    timestamp_bucket: truncate to minute to tolerate scraping time drift.
    Same sender + same content + same minute = same message.
    """
    ts_bucket = timestamp_iso[:16] if timestamp_iso else ""  # "2026-02-10T22:15"
    raw = f"{sender}|{content.strip()}|{ts_bucket}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "contacts.json")

MAX_MESSAGES = 500  # 单个联系人最大消息数

# 关系功能新字段的默认值（用于旧联系人数据迁移）
_RELATIONSHIP_DEFAULTS = {
    "interest_level": "none",           # none / interested / hot
    "relationship_stage": "new",        # new / flirting / dating
    "last_proactive_at": "",            # 上次主动联系时间（ISO）
    "proactive_interval_hours": 72,     # 主动联系间隔（小时）
    "platform": "instagram",            # 平台标记（为多平台预留）
    "last_reminded_at": "",             # 上次提醒时间（防重复提醒）
}


def _load():
    """加载数据库"""
    if not os.path.exists(DB_PATH):
        return {"contacts": {}}
    with open(DB_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _save(db):
    """保存数据库（原子写入 + 权限修复）"""
    tmp_path = DB_PATH + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)
    os.rename(tmp_path, DB_PATH)  # 原子操作
    os.chmod(DB_PATH, stat.S_IRUSR | stat.S_IWUSR)  # 600 权限


def _ensure_fields(contact):
    """为旧联系人自动补全缺失的关系字段（读取时调用，无需写回磁盘）"""
    for key, default in _RELATIONSHIP_DEFAULTS.items():
        if key not in contact:
            contact[key] = default
    return contact


def add_contact(ig_username, display_name=None, nickname=None, notes="", tags=None, category="friend"):
    """添加联系人"""
    db = _load()
    if ig_username in db["contacts"]:
        print(f"联系人 '{ig_username}' 已存在，使用 update_contact 更新")
        return db["contacts"][ig_username]

    now = datetime.now().isoformat()
    contact = {
        "ig_username": ig_username,
        "display_name": display_name or ig_username,
        "nickname": nickname or "",
        "notes": notes,
        "tags": tags or [],
        "category": category,
        "avatar_url": "",
        "created_at": now,
        "updated_at": now,
        "last_chat_at": "",
        "message_count": 0,
        "messages": [],
        # 关系功能字段
        "interest_level": "none",
        "relationship_stage": "new",
        "last_proactive_at": "",
        "proactive_interval_hours": 72,
        "platform": "instagram",
        "last_reminded_at": "",
    }
    db["contacts"][ig_username] = contact
    _save(db)
    return contact


def update_contact(ig_username, **kwargs):
    """更新联系人信息"""
    db = _load()
    if ig_username not in db["contacts"]:
        print(f"联系人 '{ig_username}' 不存在")
        return None

    contact = db["contacts"][ig_username]
    _ensure_fields(contact)  # 确保旧联系人有所有字段
    for key in ("display_name", "nickname", "notes", "tags", "category", "avatar_url",
                "interest_level", "relationship_stage", "last_proactive_at",
                "proactive_interval_hours", "platform", "last_reminded_at"):
        if key in kwargs:
            contact[key] = kwargs[key]
    contact["updated_at"] = datetime.now().isoformat()
    _save(db)
    return contact


def delete_contact(ig_username):
    """删除联系人"""
    db = _load()
    if ig_username in db["contacts"]:
        del db["contacts"][ig_username]
        _save(db)
        return True
    return False


def get_contact(ig_username):
    """获取单个联系人（自动补全关系字段）"""
    db = _load()
    contact = db["contacts"].get(ig_username)
    if contact:
        _ensure_fields(contact)
    return contact


def contact_exists(ig_username):
    """快速检查联系人是否存在"""
    db = _load()
    return ig_username in db["contacts"]


def list_contacts(category=None, tag=None):
    """列出联系人（自动补全关系字段）"""
    db = _load()
    results = []
    for c in db["contacts"].values():
        _ensure_fields(c)
        if category and c.get("category") != category:
            continue
        if tag and tag not in c.get("tags", []):
            continue
        results.append(c)
    return results


def search_contacts(keyword):
    """搜索联系人（用户名、昵称、备注）"""
    db = _load()
    keyword = keyword.lower()
    results = []
    for c in db["contacts"].values():
        if (keyword in c.get("ig_username", "").lower() or
                keyword in c.get("display_name", "").lower() or
                keyword in c.get("nickname", "").lower() or
                keyword in c.get("notes", "").lower()):
            results.append(c)
    return results


def add_message(ig_username, sender, content, msg_type="text", timestamp=None, sync_source="inbox_preview"):
    """Add message with fingerprint deduplication.

    Returns the message dict if stored, None if deduplicated (already exists).
    """
    db = _load()
    if ig_username not in db["contacts"]:
        add_contact(ig_username)
        db = _load()

    now = timestamp or datetime.now().isoformat()
    fp = message_fingerprint(sender, content, now)

    # Dedup: check last 200 messages for same fingerprint
    existing = db["contacts"][ig_username].get("messages", [])
    existing_fps = {m.get("fingerprint", "") for m in existing[-200:]}
    if fp in existing_fps:
        return None  # Already stored

    message = {
        "id": fp,  # Use fingerprint as ID (deterministic)
        "sender": sender,
        "content": content,
        "type": msg_type,
        "timestamp": now,
        "fingerprint": fp,
        "sync_source": sync_source,
    }
    db["contacts"][ig_username]["messages"].append(message)
    db["contacts"][ig_username]["message_count"] = len(db["contacts"][ig_username]["messages"])
    db["contacts"][ig_username]["last_chat_at"] = now
    db["contacts"][ig_username]["updated_at"] = now

    if len(db["contacts"][ig_username]["messages"]) > MAX_MESSAGES:
        db["contacts"][ig_username]["messages"] = db["contacts"][ig_username]["messages"][-MAX_MESSAGES:]
        db["contacts"][ig_username]["message_count"] = len(db["contacts"][ig_username]["messages"])

    _save(db)
    return message


def get_messages(ig_username, limit=50):
    """获取联系人的消息记录"""
    db = _load()
    contact = db["contacts"].get(ig_username)
    if not contact:
        return []
    return contact["messages"][-limit:]


def get_known_fingerprints(ig_username, limit=200) -> set:
    """Return set of fingerprints for recent messages (for dedup during scraping)."""
    db = _load()
    contact = db["contacts"].get(ig_username)
    if not contact:
        return set()
    return {m.get("fingerprint", "") for m in contact.get("messages", [])[-limit:]} - {""}


def get_latest_message(ig_username):
    """返回联系人最近一条消息，不存在则返回 None"""
    db = _load()
    contact = db["contacts"].get(ig_username)
    if not contact or not contact.get("messages"):
        return None
    return contact["messages"][-1]


def get_stats():
    """获取数据库统计"""
    db = _load()
    total_contacts = len(db["contacts"])
    total_messages = sum(c.get("message_count", 0) for c in db["contacts"].values())
    categories = {}
    for c in db["contacts"].values():
        cat = c.get("category", "unknown")
        categories[cat] = categories.get(cat, 0) + 1
    return {
        "total_contacts": total_contacts,
        "total_messages": total_messages,
        "categories": categories
    }


def get_due_contacts():
    """获取到期需要主动联系的联系人列表

    筛选逻辑：
    - interest_level != "none"（只关注被标记的联系人）
    - 到期判断：取 last_proactive_at 和 last_chat_at 中较近的时间作为基准，
      与 proactive_interval_hours 比较判断是否到期
    - 跳过：last_reminded_at 在 30 分钟内的（防重复提醒）
    """
    db = _load()
    now = datetime.now()
    due = []

    for contact in db["contacts"].values():
        _ensure_fields(contact)

        # 只关注被标记兴趣的联系人
        if contact.get("interest_level", "none") == "none":
            continue

        # 跳过最近 30 分钟内已提醒的
        last_reminded = contact.get("last_reminded_at", "")
        if last_reminded:
            try:
                reminded_time = datetime.fromisoformat(last_reminded)
                if (now - reminded_time).total_seconds() < 1800:  # 30 分钟
                    continue
            except (ValueError, TypeError):
                pass

        # 取 last_proactive_at 和 last_chat_at 中较近的作为基准
        last_proactive = contact.get("last_proactive_at", "")
        last_chat = contact.get("last_chat_at", "")

        # 解析时间，取较近的
        latest_contact_time = None
        for ts in (last_proactive, last_chat):
            if ts:
                try:
                    t = datetime.fromisoformat(ts)
                    if latest_contact_time is None or t > latest_contact_time:
                        latest_contact_time = t
                except (ValueError, TypeError):
                    pass

        # 如果从未联系过，视为立即到期
        if latest_contact_time is None:
            due.append(contact)
            continue

        # 到期判断：距离上次联系超过设定间隔
        interval_hours = contact.get("proactive_interval_hours", 72)
        elapsed_hours = (now - latest_contact_time).total_seconds() / 3600
        if elapsed_hours >= interval_hours:
            due.append(contact)

    return due


# CLI 入口
if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("用法:")
        print("  python contacts_db.py add <username> [display_name] [category]")
        print("  python contacts_db.py list [category]")
        print("  python contacts_db.py search <keyword>")
        print("  python contacts_db.py get <username>")
        print("  python contacts_db.py delete <username>")
        print("  python contacts_db.py msg <username> <sender> <content>")
        print("  python contacts_db.py history <username> [limit]")
        print("  python contacts_db.py stats")
        sys.exit(0)

    cmd = sys.argv[1]

    if cmd == "add" and len(sys.argv) >= 3:
        username = sys.argv[2]
        display = sys.argv[3] if len(sys.argv) > 3 else None
        cat = sys.argv[4] if len(sys.argv) > 4 else "friend"
        r = add_contact(username, display_name=display, category=cat)
        print(json.dumps(r, ensure_ascii=False, indent=2))

    elif cmd == "list":
        cat = sys.argv[2] if len(sys.argv) > 2 else None
        contacts = list_contacts(category=cat)
        for c in contacts:
            print(f"  {c['ig_username']:20s}  {c['display_name']:15s}  [{c['category']}]  msgs:{c['message_count']}")
        print(f"\n共 {len(contacts)} 个联系人")

    elif cmd == "search" and len(sys.argv) >= 3:
        results = search_contacts(sys.argv[2])
        for c in results:
            print(f"  {c['ig_username']:20s}  {c['display_name']:15s}  [{c['category']}]")
        print(f"\n找到 {len(results)} 个联系人")

    elif cmd == "get" and len(sys.argv) >= 3:
        c = get_contact(sys.argv[2])
        if c:
            print(json.dumps(c, ensure_ascii=False, indent=2))
        else:
            print(f"联系人 '{sys.argv[2]}' 不存在")

    elif cmd == "delete" and len(sys.argv) >= 3:
        if delete_contact(sys.argv[2]):
            print(f"已删除 '{sys.argv[2]}'")
        else:
            print(f"联系人 '{sys.argv[2]}' 不存在")

    elif cmd == "msg" and len(sys.argv) >= 5:
        r = add_message(sys.argv[2], sys.argv[3], " ".join(sys.argv[4:]))
        print(json.dumps(r, ensure_ascii=False, indent=2))

    elif cmd == "history" and len(sys.argv) >= 3:
        limit = int(sys.argv[3]) if len(sys.argv) > 3 else 50
        msgs = get_messages(sys.argv[2], limit)
        for m in msgs:
            direction = "→" if m["sender"] == "me" else "←"
            print(f"  {m['timestamp'][:16]}  {direction} {m['content'][:60]}")
        print(f"\n共 {len(msgs)} 条消息")

    elif cmd == "stats":
        s = get_stats()
        print(json.dumps(s, ensure_ascii=False, indent=2))

    else:
        print(f"未知命令: {cmd}")
