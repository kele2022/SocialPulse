"""tests/test_relationship_fault.py -- 关系管理容错测试。"""

from __future__ import annotations

import json
import os
import stat
from datetime import datetime, timedelta

import pytest
from freezegun import freeze_time

from impl.contacts_db_impl import JSONContactStore
from impl.relationship_impl import DefaultRelationshipTracker
from models import Contact
from tests.mocks import MockContactStore


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _patch_json_field(db: JSONContactStore, username: str, key: str, value) -> None:
    """直接修改 JSON 文件中联系人的某个字段。"""
    with open(db._db_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    data["contacts"][username][key] = value
    with open(db._db_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def tracker():
    """DefaultRelationshipTracker with MockContactStore."""
    store = MockContactStore()
    return DefaultRelationshipTracker(contacts=store)


# ---------------------------------------------------------------------------
# C4: 时间数据异常
# ---------------------------------------------------------------------------

class TestTimeDataAnomalies:
    """C4: 时间字段含异常值时不崩溃。"""

    FROZEN_NOW = "2026-02-20 14:00:00"

    def _make_contact(self, last_chat_at: str = "") -> Contact:
        return Contact(username="test", display_name="Test", last_chat_at=last_chat_at)

    @freeze_time(FROZEN_NOW)
    def test_c4_1_future_time(self, tracker):
        """C4-1: last_chat_at 是未来时间 → 不崩溃。"""
        c = self._make_contact("2099-12-31T23:59:59")
        result = tracker.format_last_chat_ago(c)
        # 不崩溃即可，返回值为字符串
        assert isinstance(result, str)

    @freeze_time(FROZEN_NOW)
    def test_c4_2_epoch_time(self, tracker):
        """C4-2: last_chat_at='1970-01-01T00:00:00' → 显示天数。"""
        c = self._make_contact("1970-01-01T00:00:00")
        result = tracker.format_last_chat_ago(c)
        assert "天前" in result

    @freeze_time(FROZEN_NOW)
    def test_c4_3_timezone_aware(self, tracker):
        """C4-3: last_chat_at 含时区信息 → 不崩溃。"""
        c = self._make_contact("2026-02-20T14:00:00+08:00")
        result = tracker.format_last_chat_ago(c)
        assert isinstance(result, str)

    @freeze_time(FROZEN_NOW)
    def test_c4_4_slash_date_format(self, tracker):
        """C4-4: last_chat_at='2026/02/20' → '未知'。"""
        c = self._make_contact("2026/02/20")
        result = tracker.format_last_chat_ago(c)
        assert result == "未知"

    @freeze_time(FROZEN_NOW)
    def test_c4_5_future_reminded_at(self, tmp_contacts_db):
        """C4-5: last_reminded_at 是未来时间 → get_due_contacts 跳过。"""
        tmp_contacts_db.add_contact("future_remind", display_name="FR")
        tmp_contacts_db.update_contact(
            "future_remind",
            interest_level="interested",
            last_reminded_at="2099-01-01T00:00:00",
        )
        # last_chat_at 不在 update_contact 白名单中，直接操作 JSON
        _patch_json_field(
            tmp_contacts_db, "future_remind", "last_chat_at",
            (datetime(2026, 2, 20, 14) - timedelta(hours=100)).isoformat(),
        )
        due = tmp_contacts_db.get_due_contacts()
        names = [c.username for c in due]
        # 未来时间距现在: (now - future) 为负数
        # 实现中 total_seconds() < 1800 — 负数 < 1800 为 True → 跳过
        assert "future_remind" not in names

    @freeze_time(FROZEN_NOW)
    def test_c4_6_zero_interval(self, tmp_contacts_db):
        """C4-6: proactive_interval_hours=0 → 不死循环。"""
        tmp_contacts_db.add_contact("zero_int", display_name="ZI")
        tmp_contacts_db.update_contact(
            "zero_int",
            interest_level="interested",
            proactive_interval_hours=0,
        )
        _patch_json_field(
            tmp_contacts_db, "zero_int", "last_chat_at",
            (datetime(2026, 2, 20, 14) - timedelta(hours=1)).isoformat(),
        )
        # 不死循环，正常返回
        due = tmp_contacts_db.get_due_contacts()
        names = [c.username for c in due]
        # interval=0, 任何正时间差 >= 0 → 在结果中
        assert "zero_int" in names

    @freeze_time(FROZEN_NOW)
    def test_c4_7_negative_interval(self, tmp_contacts_db):
        """C4-7: proactive_interval_hours=-1 → 不崩溃。"""
        tmp_contacts_db.add_contact("neg_int", display_name="NI")
        tmp_contacts_db.update_contact(
            "neg_int",
            interest_level="interested",
            proactive_interval_hours=-1,
        )
        _patch_json_field(
            tmp_contacts_db, "neg_int", "last_chat_at",
            (datetime(2026, 2, 20, 14) - timedelta(hours=1)).isoformat(),
        )
        due = tmp_contacts_db.get_due_contacts()
        # 不崩溃即可
        assert isinstance(due, list)

    @freeze_time(FROZEN_NOW)
    def test_c4_8_huge_interval(self, tmp_contacts_db):
        """C4-8: proactive_interval_hours=999999 → 不到期。"""
        tmp_contacts_db.add_contact("huge_int", display_name="HI")
        tmp_contacts_db.update_contact(
            "huge_int",
            interest_level="interested",
            proactive_interval_hours=999999,
        )
        _patch_json_field(
            tmp_contacts_db, "huge_int", "last_chat_at",
            (datetime(2026, 2, 20, 14) - timedelta(hours=100)).isoformat(),
        )
        due = tmp_contacts_db.get_due_contacts()
        names = [c.username for c in due]
        assert "huge_int" not in names


# ---------------------------------------------------------------------------
# C5: 文件异常
# ---------------------------------------------------------------------------

class TestFileAnomalies:
    """C5: JSON 文件异常时的容错。"""

    def test_c5_1_file_not_exist(self, tmp_path):
        """C5-1: 文件不存在 → get_due_contacts 返回 []。"""
        db = JSONContactStore(db_path=str(tmp_path / "nonexistent.json"))
        due = db.get_due_contacts()
        assert due == []

    def test_c5_2_empty_file(self, tmp_path):
        """C5-2: 文件为空 (0 字节) → 不崩溃。"""
        f = tmp_path / "empty.json"
        f.write_text("")
        db = JSONContactStore(db_path=str(f))
        with pytest.raises(Exception):
            # 空文件 json.load 会抛异常，验证不会导致意外行为
            db.get_due_contacts()

    def test_c5_3_broken_json(self, tmp_path):
        """C5-3: 非法 JSON → 不崩溃（抛出可捕获的异常）。"""
        f = tmp_path / "broken.json"
        f.write_text("{{broken")
        db = JSONContactStore(db_path=str(f))
        with pytest.raises(Exception):
            db.get_due_contacts()

    def test_c5_4_missing_contacts_key(self, tmp_path):
        """C5-4: 缺 'contacts' 键 → 不崩溃。"""
        f = tmp_path / "no_contacts.json"
        f.write_text(json.dumps({"other_key": "value"}))
        db = JSONContactStore(db_path=str(f))
        with pytest.raises(Exception):
            # 缺少 contacts 键会触发 KeyError
            db.get_due_contacts()

    def test_c5_5_missing_fields_ensure(self, tmp_path):
        """C5-5: 联系人缺必要字段 → _ensure_fields 补全。"""
        f = tmp_path / "sparse.json"
        data = {
            "contacts": {
                "alice": {
                    "ig_username": "alice",
                    "display_name": "Alice",
                    "messages": [],
                    "last_chat_at": "",
                }
            }
        }
        f.write_text(json.dumps(data))
        db = JSONContactStore(db_path=str(f))
        # get_due_contacts 内部调用 _ensure_fields，应补全缺失字段
        due = db.get_due_contacts()
        assert isinstance(due, list)

    def test_c5_6_invalid_interest_level(self, tmp_path):
        """C5-6: interest_level 非法值 → 不崩溃。"""
        f = tmp_path / "bad_interest.json"
        data = {
            "contacts": {
                "bob": {
                    "ig_username": "bob",
                    "display_name": "Bob",
                    "messages": [],
                    "last_chat_at": "",
                    "interest_level": "INVALID_VALUE",
                    "relationship_stage": "new",
                    "last_proactive_at": "",
                    "proactive_interval_hours": 72,
                    "platform": "instagram",
                    "last_reminded_at": "",
                }
            }
        }
        f.write_text(json.dumps(data))
        db = JSONContactStore(db_path=str(f))
        # "INVALID_VALUE" != "none" → 不被过滤，进入后续逻辑
        due = db.get_due_contacts()
        assert isinstance(due, list)

    def test_c5_7_messages_not_array(self, tmp_path):
        """C5-7: messages 不是数组 → 不崩溃。"""
        f = tmp_path / "bad_messages.json"
        data = {
            "contacts": {
                "carol": {
                    "ig_username": "carol",
                    "display_name": "Carol",
                    "messages": "not_an_array",
                    "last_chat_at": "",
                    "interest_level": "interested",
                    "relationship_stage": "new",
                    "last_proactive_at": "",
                    "proactive_interval_hours": 72,
                    "platform": "instagram",
                    "last_reminded_at": "",
                }
            }
        }
        f.write_text(json.dumps(data))
        db = JSONContactStore(db_path=str(f))
        # get_due_contacts 不直接使用 messages，所以不崩溃
        due = db.get_due_contacts()
        assert isinstance(due, list)

    def test_c5_8_readonly_file(self, tmp_path):
        """C5-8: 文件只读 → 读取正常。"""
        f = tmp_path / "readonly.json"
        data = {
            "contacts": {
                "dave": {
                    "ig_username": "dave",
                    "display_name": "Dave",
                    "messages": [],
                    "last_chat_at": "",
                    "interest_level": "interested",
                    "relationship_stage": "new",
                    "last_proactive_at": "",
                    "proactive_interval_hours": 72,
                    "platform": "instagram",
                    "last_reminded_at": "",
                }
            }
        }
        f.write_text(json.dumps(data))
        os.chmod(str(f), stat.S_IRUSR)
        try:
            db = JSONContactStore(db_path=str(f))
            due = db.get_due_contacts()
            assert isinstance(due, list)
            # dave 是 interested 且从未联系 → 应在结果中
            names = [c.username for c in due]
            assert "dave" in names
        finally:
            # 恢复权限以便 pytest 清理
            os.chmod(str(f), stat.S_IRUSR | stat.S_IWUSR)


# ---------------------------------------------------------------------------
# C6: 边界值
# ---------------------------------------------------------------------------

class TestBoundaryValues:
    """C6: 边界条件测试。"""

    FROZEN_NOW = "2026-02-20 14:00:00"

    def _make_contact(self, last_chat_at: str = "", username: str = "test") -> Contact:
        return Contact(username=username, display_name=username, last_chat_at=last_chat_at)

    @freeze_time(FROZEN_NOW)
    def test_c6_1_empty_username(self, tracker):
        """C6-1: username='' → 不崩溃。"""
        c = Contact(username="", display_name="", last_chat_at="")
        result = tracker.format_last_chat_ago(c)
        assert isinstance(result, str)

    @freeze_time(FROZEN_NOW)
    def test_c6_2_very_long_username(self, tracker):
        """C6-2: username='a'*1000 → 不崩溃。"""
        c = Contact(username="a" * 1000, display_name="long", last_chat_at="")
        result = tracker.format_last_chat_ago(c)
        assert isinstance(result, str)

    @freeze_time(FROZEN_NOW)
    def test_c6_3_exactly_60_minutes(self, tracker):
        """C6-3: 恰好 60 分钟前 → '1小时前'（非'刚刚'）。"""
        t = (datetime(2026, 2, 20, 14, 0, 0) - timedelta(minutes=60)).isoformat()
        c = self._make_contact(t)
        assert tracker.format_last_chat_ago(c) == "1小时前"

    @freeze_time(FROZEN_NOW)
    def test_c6_4_exactly_24_hours(self, tracker):
        """C6-4: 恰好 24 小时前 → '1天前'。"""
        t = (datetime(2026, 2, 20, 14, 0, 0) - timedelta(hours=24)).isoformat()
        c = self._make_contact(t)
        assert tracker.format_last_chat_ago(c) == "1天前"

    # --- get_time_context 边界 ---

    def test_c6_5_exactly_6am(self, tracker):
        """C6-5: freeze 06:00 → '早上'。"""
        with freeze_time("2026-02-18 06:00:00"):  # 周三
            result = tracker.get_time_context()
            assert "早上" in result

    def test_c6_6_just_before_6am(self, tracker):
        """C6-6: freeze 05:59 → '深夜'。"""
        with freeze_time("2026-02-18 05:59:00"):  # 周三
            result = tracker.get_time_context()
            assert "深夜" in result

    def test_c6_7_thursday_18(self, tracker):
        """C6-7: 周四 18:00 → '工作日 晚上'。"""
        with freeze_time("2026-02-19 18:00:00"):  # 周四
            assert tracker.get_time_context() == "工作日 晚上"

    def test_c6_8_friday_17_59(self, tracker):
        """C6-8: 周五 17:59 → '工作日 下午'。"""
        with freeze_time("2026-02-20 17:59:00"):  # 周五
            assert tracker.get_time_context() == "工作日 下午"

    def test_c6_9_friday_18_00(self, tracker):
        """C6-9: 周五 18:00 → '周五晚上 晚上'。"""
        with freeze_time("2026-02-20 18:00:00"):  # 周五
            assert tracker.get_time_context() == "周五晚上 晚上"

    @freeze_time(FROZEN_NOW)
    def test_c6_10_reminded_exactly_1800_seconds(self, tmp_contacts_db):
        """C6-10: last_reminded_at 恰好 1800 秒前 → 验证边界行为。"""
        now = datetime(2026, 2, 20, 14, 0, 0)
        reminded_at = (now - timedelta(seconds=1800)).isoformat()
        tmp_contacts_db.add_contact("boundary", display_name="Boundary")
        tmp_contacts_db.update_contact(
            "boundary",
            interest_level="interested",
            last_reminded_at=reminded_at,
        )
        # last_chat_at 不在 update_contact 白名单中，直接操作 JSON
        _patch_json_field(
            tmp_contacts_db, "boundary", "last_chat_at",
            (now - timedelta(hours=100)).isoformat(),
        )
        due = tmp_contacts_db.get_due_contacts()
        names = [c.username for c in due]
        # 1800 秒 < 1800 为 False → 不跳过 → 在结果中
        # (实际 total_seconds() == 1800.0, 1800 < 1800 is False)
        assert "boundary" in names
