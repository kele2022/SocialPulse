#!/usr/bin/env python3
"""Instagram 联系人数据库 - JSON 文件存储"""

import json
import os
import stat
import uuid
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "contacts.json")

MAX_MESSAGES = 500  # 单个联系人最大消息数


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
        "messages": []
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
    for key in ("display_name", "nickname", "notes", "tags", "category", "avatar_url"):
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
    """获取单个联系人"""
    db = _load()
    return db["contacts"].get(ig_username)


def contact_exists(ig_username):
    """快速检查联系人是否存在"""
    db = _load()
    return ig_username in db["contacts"]


def list_contacts(category=None, tag=None):
    """列出联系人"""
    db = _load()
    results = []
    for c in db["contacts"].values():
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


def add_message(ig_username, sender, content, msg_type="text", timestamp=None):
    """添加消息记录
    sender: "me" 表示自己发送, 其他值表示对方发送
    """
    db = _load()
    if ig_username not in db["contacts"]:
        add_contact(ig_username)
        db = _load()

    now = timestamp or datetime.now().isoformat()
    message = {
        "id": str(uuid.uuid4())[:8],
        "sender": sender,
        "content": content,
        "type": msg_type,
        "timestamp": now
    }
    db["contacts"][ig_username]["messages"].append(message)
    db["contacts"][ig_username]["message_count"] += 1
    db["contacts"][ig_username]["last_chat_at"] = now
    db["contacts"][ig_username]["updated_at"] = now

    # 消息数量上限，超过时保留最新的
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
