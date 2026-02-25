"""tests/test_relationship_unit.py -- 关系追踪器纯逻辑单元测试。"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from freezegun import freeze_time

from impl.relationship_impl import DefaultRelationshipTracker
from models import Contact, StageInfo
from tests.mocks import MockContactStore


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def tracker():
    """DefaultRelationshipTracker with MockContactStore."""
    store = MockContactStore()
    return DefaultRelationshipTracker(contacts=store)


# ---------------------------------------------------------------------------
# B1: get_stage_info — 阶段信息
# ---------------------------------------------------------------------------

class TestGetStageInfo:
    """B1: 阶段信息查询。"""

    @pytest.mark.parametrize("stage, expected_label, expected_emoji, expected_interval", [
        pytest.param("new", "新认识", "✨", 72, id="B1-1_new"),
        pytest.param("flirting", "暧昧", "🔥", 48, id="B1-2_flirting"),
        pytest.param("dating", "约会", "💕", 24, id="B1-3_dating"),
    ])
    def test_known_stages(self, tracker, stage, expected_label, expected_emoji, expected_interval):
        info = tracker.get_stage_info(stage)
        assert isinstance(info, StageInfo)
        assert info.label == expected_label
        assert info.emoji == expected_emoji
        assert info.interval_h == expected_interval

    def test_nonexistent_stage_falls_back_to_new(self, tracker):
        """B1-4: 不存在的阶段兜底返回 new 的 StageInfo。"""
        info = tracker.get_stage_info("nonexistent")
        new_info = tracker.get_stage_info("new")
        assert info.label == new_info.label
        assert info.emoji == new_info.emoji
        assert info.interval_h == new_info.interval_h


# ---------------------------------------------------------------------------
# B2: format_last_chat_ago — 时间展示
# ---------------------------------------------------------------------------

class TestFormatLastChatAgo:
    """B2: 最后聊天时间展示。"""

    # 固定当前时间为 2026-02-20 14:00:00
    FROZEN_TIME = "2026-02-20 14:00:00"

    def _make_contact(self, last_chat_at: str = "") -> Contact:
        return Contact(username="test", display_name="Test", last_chat_at=last_chat_at)

    @freeze_time(FROZEN_TIME)
    def test_empty_last_chat(self, tracker):
        """B2-1: last_chat_at 为空 → '从未聊过'。"""
        c = self._make_contact("")
        assert tracker.format_last_chat_ago(c) == "从未聊过"

    @freeze_time(FROZEN_TIME)
    def test_30_minutes_ago(self, tracker):
        """B2-2: 30 分钟前 → '刚刚'。"""
        t = (datetime(2026, 2, 20, 14, 0, 0) - timedelta(minutes=30)).isoformat()
        c = self._make_contact(t)
        assert tracker.format_last_chat_ago(c) == "刚刚"

    @freeze_time(FROZEN_TIME)
    def test_5_hours_ago(self, tracker):
        """B2-3: 5 小时前 → '5小时前'。"""
        t = (datetime(2026, 2, 20, 14, 0, 0) - timedelta(hours=5)).isoformat()
        c = self._make_contact(t)
        assert tracker.format_last_chat_ago(c) == "5小时前"

    @freeze_time(FROZEN_TIME)
    def test_72_hours_ago(self, tracker):
        """B2-4: 72 小时前 → '3天前'。"""
        t = (datetime(2026, 2, 20, 14, 0, 0) - timedelta(hours=72)).isoformat()
        c = self._make_contact(t)
        assert tracker.format_last_chat_ago(c) == "3天前"

    @freeze_time(FROZEN_TIME)
    def test_invalid_date(self, tracker):
        """B2-5: 非法日期字符串 → '未知'。"""
        c = self._make_contact("not-a-date")
        assert tracker.format_last_chat_ago(c) == "未知"


# ---------------------------------------------------------------------------
# B3: get_time_context — 时间上下文
# ---------------------------------------------------------------------------

class TestGetTimeContext:
    """B3: 时间上下文。"""

    @pytest.mark.parametrize("frozen_time, expected", [
        pytest.param("2026-02-16 09:00:00", "工作日 早上", id="B3-1_monday_morning"),
        pytest.param("2026-02-18 12:30:00", "工作日 中午", id="B3-2_wednesday_noon"),
        pytest.param("2026-02-17 15:00:00", "工作日 下午", id="B3-3_tuesday_afternoon"),
        pytest.param("2026-02-19 20:00:00", "工作日 晚上", id="B3-4_thursday_evening"),
        pytest.param("2026-02-16 02:00:00", "工作日 深夜", id="B3-5_monday_latenight"),
        pytest.param("2026-02-20 19:00:00", "周五晚上 晚上", id="B3-6_friday_evening"),
        pytest.param("2026-02-21 14:00:00", "周末 下午", id="B3-7_saturday_afternoon"),
        pytest.param("2026-02-22 10:00:00", "周末 早上", id="B3-8_sunday_morning"),
    ])
    def test_time_context(self, tracker, frozen_time, expected):
        with freeze_time(frozen_time):
            assert tracker.get_time_context() == expected
