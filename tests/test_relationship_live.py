"""tests/test_relationship_live.py -- 真实 JSON 文件测试 get_due_contacts。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest
from freezegun import freeze_time

from impl.contacts_db_impl import JSONContactStore


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

FROZEN_NOW = "2026-02-20 14:00:00"


def _add_contact(
    db: JSONContactStore,
    name: str,
    interest: str = "interested",
    interval: int = 72,
    chat_ago_h: float | None = None,
    proactive_ago_h: float | None = None,
    reminded_ago_min: float | None = None,
) -> None:
    """快速添加带时间属性的联系人。

    Note: update_contact 不支持 last_chat_at 字段，
    因此需要直接操作 JSON 文件来设置该字段。
    """
    db.add_contact(name, display_name=name)
    now = datetime.now()

    # 通过 update_contact 设置支持的字段
    updates: dict = {
        "interest_level": interest,
        "proactive_interval_hours": interval,
    }
    if proactive_ago_h is not None:
        updates["last_proactive_at"] = (now - timedelta(hours=proactive_ago_h)).isoformat()
    if reminded_ago_min is not None:
        updates["last_reminded_at"] = (now - timedelta(minutes=reminded_ago_min)).isoformat()
    db.update_contact(name, **updates)

    # last_chat_at 不在 update_contact 白名单中，直接操作 JSON
    if chat_ago_h is not None:
        _patch_json_field(db, name, "last_chat_at",
                          (now - timedelta(hours=chat_ago_h)).isoformat())


def _patch_json_field(db: JSONContactStore, username: str, key: str, value) -> None:
    """直接修改 JSON 文件中联系人的某个字段。"""
    with open(db._db_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    data["contacts"][username][key] = value
    with open(db._db_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# B4: get_due_contacts — 真实 JSON 文件测试
# ---------------------------------------------------------------------------

class TestGetDueContacts:
    """B4: get_due_contacts 各场景测试。"""

    @freeze_time(FROZEN_NOW)
    def test_b4_1_none_interest_not_reminded(self, tmp_contacts_db):
        """B4-1: interest='none' 不提醒，即使超过 interval。"""
        _add_contact(tmp_contacts_db, "alice", interest="none", chat_ago_h=120)
        due = tmp_contacts_db.get_due_contacts()
        names = [c.username for c in due]
        assert "alice" not in names

    @freeze_time(FROZEN_NOW)
    def test_b4_2_interested_past_interval(self, tmp_contacts_db):
        """B4-2: interested 超过 interval → 提醒。"""
        _add_contact(tmp_contacts_db, "bob", interest="interested", chat_ago_h=100, interval=72)
        due = tmp_contacts_db.get_due_contacts()
        names = [c.username for c in due]
        assert "bob" in names

    @freeze_time(FROZEN_NOW)
    def test_b4_3_not_past_interval(self, tmp_contacts_db):
        """B4-3: 未超过 interval → 不提醒。"""
        _add_contact(tmp_contacts_db, "carol", interest="interested", chat_ago_h=10, interval=72)
        due = tmp_contacts_db.get_due_contacts()
        names = [c.username for c in due]
        assert "carol" not in names

    @freeze_time(FROZEN_NOW)
    def test_b4_4_hot_past_interval(self, tmp_contacts_db):
        """B4-4: hot 超过 interval → 提醒。"""
        _add_contact(tmp_contacts_db, "dave", interest="hot", chat_ago_h=50, interval=48)
        due = tmp_contacts_db.get_due_contacts()
        names = [c.username for c in due]
        assert "dave" in names

    @freeze_time(FROZEN_NOW)
    def test_b4_5_recently_reminded_cooldown(self, tmp_contacts_db):
        """B4-5: 超过 interval 但 10 分钟前刚提醒 → 冷却中不提醒。"""
        _add_contact(
            tmp_contacts_db, "eve",
            interest="interested", chat_ago_h=100, interval=72,
            reminded_ago_min=10,
        )
        due = tmp_contacts_db.get_due_contacts()
        names = [c.username for c in due]
        assert "eve" not in names

    @freeze_time(FROZEN_NOW)
    def test_b4_6_cooldown_expired(self, tmp_contacts_db):
        """B4-6: 超过 interval 且冷却已过（40 分钟前提醒）→ 提醒。"""
        _add_contact(
            tmp_contacts_db, "frank",
            interest="interested", chat_ago_h=100, interval=72,
            reminded_ago_min=40,
        )
        due = tmp_contacts_db.get_due_contacts()
        names = [c.username for c in due]
        assert "frank" in names

    @freeze_time(FROZEN_NOW)
    def test_b4_7_never_contacted(self, tmp_contacts_db):
        """B4-7: interested 但从未联系过 → 在结果中。"""
        _add_contact(
            tmp_contacts_db, "grace",
            interest="interested",
            chat_ago_h=None, proactive_ago_h=None,
        )
        due = tmp_contacts_db.get_due_contacts()
        names = [c.username for c in due]
        assert "grace" in names

    @freeze_time(FROZEN_NOW)
    def test_b4_8_proactive_more_recent(self, tmp_contacts_db):
        """B4-8: proactive 更近（1h 前）→ 未超 interval → 不提醒。"""
        _add_contact(
            tmp_contacts_db, "henry",
            interest="interested",
            proactive_ago_h=1, chat_ago_h=120, interval=72,
        )
        due = tmp_contacts_db.get_due_contacts()
        names = [c.username for c in due]
        assert "henry" not in names

    @freeze_time(FROZEN_NOW)
    def test_b4_9_chat_more_recent(self, tmp_contacts_db):
        """B4-9: chat 更近（1h 前）→ 未超 interval → 不提醒。"""
        _add_contact(
            tmp_contacts_db, "iris",
            interest="interested",
            chat_ago_h=1, proactive_ago_h=120, interval=72,
        )
        due = tmp_contacts_db.get_due_contacts()
        names = [c.username for c in due]
        assert "iris" not in names

    @freeze_time(FROZEN_NOW)
    def test_b4_10_mixed_contacts(self, tmp_contacts_db):
        """B4-10: 6 个不同条件的联系人混合测试。"""
        # 1) none → 不提醒
        _add_contact(tmp_contacts_db, "p1", interest="none", chat_ago_h=200)
        # 2) interested 超过 interval → 提醒
        _add_contact(tmp_contacts_db, "p2", interest="interested", chat_ago_h=100, interval=72)
        # 3) interested 未超 interval → 不提醒
        _add_contact(tmp_contacts_db, "p3", interest="interested", chat_ago_h=10, interval=72)
        # 4) hot 超过 interval → 提醒
        _add_contact(tmp_contacts_db, "p4", interest="hot", chat_ago_h=50, interval=48)
        # 5) interested 超过 interval 但刚提醒 → 不提醒
        _add_contact(tmp_contacts_db, "p5", interest="interested", chat_ago_h=100, interval=72, reminded_ago_min=10)
        # 6) interested 从未联系 → 提醒
        _add_contact(tmp_contacts_db, "p6", interest="interested")

        due = tmp_contacts_db.get_due_contacts()
        names = {c.username for c in due}

        # 应在结果中: p2, p4, p6
        assert "p2" in names
        assert "p4" in names
        assert "p6" in names
        # 不应在结果中: p1, p3, p5
        assert "p1" not in names
        assert "p3" not in names
        assert "p5" not in names
        assert len(due) == 3
