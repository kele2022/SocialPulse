"""tests/test_smoke.py -- 阶段 1.5 冒烟测试。"""

import asyncio
import json

import pytest

from models import (
    CheckResult, Contact, Conversation, Message, NewMessage,
    NewMessageKind, NotificationEvent, SendResult, SuggestionContext,
    UserAction,
)
from tests.mocks import (
    MockBrowserAutomation,
    MockContactStore,
    MockNotificationChannel,
    MockPlatformMonitor,
    MockPlatformSender,
    MockRelationshipTracker,
    MockSuggestionEngine,
)


# ── 1.5.1: CDPBasedMonitor.check_for_new 冒烟测试 ──

@pytest.mark.asyncio
async def test_cdp_based_monitor_check_for_new():
    """用 Mock 走完 CDPBasedMonitor.check_for_new() 全流程。"""
    from impl.cdp_base import CDPBasedMonitor

    browser = MockBrowserAutomation()
    contacts = MockContactStore()

    # 模拟 JS 返回的收件箱数据
    fake_inbox = json.dumps([
        {
            "display_name": "Alice",
            "last_message": "嗨！你好",
            "snippet_sender": "them",
            "relative_time": "3分钟",
            "thread_url": "Alice",
            "thread_id": "123",
        }
    ])
    browser._js_results["default"] = fake_inbox

    # 创建一个具体子类用于测试
    class TestMonitor(CDPBasedMonitor):
        @property
        def platform_id(self): return "test"

        @property
        def inbox_url(self): return "http://test/inbox"

        def scrape_js(self): return "return []"

        async def _scroll_inbox(self, conn): return False

        def _load_last_state(self): return {"conversations": {}}

        def _save_state(self, conversations): pass

    monitor = TestMonitor(browser=browser, contacts=contacts)
    result = await monitor.check_for_new()

    assert result.login_ok is True
    assert len(result.new_messages) == 1
    assert result.new_messages[0].display_name == "Alice"
    assert result.new_messages[0].kind == NewMessageKind.NEW_CONVERSATION
    assert browser.connect_count == 1
    assert browser.close_count == 1


# ── 1.5.1: CDPBasedSender.reply_to 冒烟测试 ──

@pytest.mark.asyncio
async def test_cdp_based_sender_reply_to():
    """用 Mock 走完 CDPBasedSender.reply_to() 全流程。"""
    from impl.cdp_base import CDPBasedSender

    browser = MockBrowserAutomation()
    contacts = MockContactStore()

    class TestSender(CDPBasedSender):
        @property
        def platform_id(self): return "test"

        @property
        def inbox_url(self): return "http://test/inbox"

        async def _find_and_click_contact(self, conn, name):
            return {"success": True, "matched": name}

        async def _send_message_in_thread(self, conn, message):
            return {"success": True}

    sender = TestSender(browser=browser, contacts=contacts)
    result = await sender.reply_to("Alice", "你好！")

    assert result.success is True
    assert result.contact == "Alice"
    assert result.message == "你好！"
    assert result.via == "inbox"
    assert browser.connect_count == 1
    assert browser.close_count == 1


# ── 1.5.1: frozen dataclass 序列化 ──

def test_frozen_dataclass_serialization():
    """验证 frozen dataclass 的 tuple 字段兼容性。"""
    result = CheckResult(
        new_messages=(
            NewMessage(display_name="Bob", last_message="hi"),
        ),
        login_ok=True,
    )
    assert isinstance(result.new_messages, tuple)
    assert len(result.new_messages) == 1
    assert result.new_messages[0].display_name == "Bob"

    event = NotificationEvent(
        event_type="new_message",
        suggestions=("建议1", "建议2"),
    )
    assert isinstance(event.suggestions, tuple)

    action = UserAction(
        action="reply",
        extra=(("chat_id", 123),),
    )
    assert isinstance(action.extra, tuple)


# ── 1.5.3: Contact dataclass 字段完整性 ──

def test_contact_dataclass_fields():
    """验证 Contact dataclass 包含所有必需字段。"""
    from impl.contacts_db_impl import JSONContactStore

    # 模拟旧 contacts_db 返回的 dict
    raw = {
        "ig_username": "test_user",
        "display_name": "Test User",
        "nickname": "T",
        "notes": "some notes",
        "tags": ["friend", "vip"],
        "category": "friend",
        "avatar_url": "",
        "platform": "instagram",
        "interest_level": "interested",
        "relationship_stage": "flirting",
        "proactive_interval_hours": 48,
        "last_chat_at": "2026-02-10T10:00:00",
        "last_proactive_at": "2026-02-09T08:00:00",
        "last_reminded_at": "",
        "message_count": 42,
        "created_at": "2026-01-01T00:00:00",
        "updated_at": "2026-02-10T10:00:00",
    }

    contact = JSONContactStore._to_contact(raw)

    assert contact.username == "test_user"
    assert contact.display_name == "Test User"
    assert contact.nickname == "T"
    assert contact.notes == "some notes"
    assert contact.tags == ("friend", "vip")
    assert contact.category == "friend"
    assert contact.platform == "instagram"
    assert contact.interest_level == "interested"
    assert contact.relationship_stage == "flirting"
    assert contact.proactive_interval_hours == 48
    assert contact.last_chat_at == "2026-02-10T10:00:00"
    assert contact.message_count == 42


# ── 1.5.3: Message dataclass 字段完整性 ──

def test_message_dataclass_fields():
    """验证 Message dataclass 字段转换。"""
    from impl.contacts_db_impl import JSONContactStore

    raw = {
        "id": "abc123",
        "sender": "them",
        "content": "hello world",
        "type": "text",
        "timestamp": "2026-02-10T10:00:00",
        "fingerprint": "fp123",
        "sync_source": "thread_scrape",
    }

    msg = JSONContactStore._to_message(raw)

    assert msg.id == "abc123"
    assert msg.sender == "them"
    assert msg.content == "hello world"
    assert msg.type.value == "text"
    assert msg.sync_source.value == "thread_scrape"


# ── 1.5.4: CDP 连接生命周期 ──

@pytest.mark.asyncio
async def test_connection_lifecycle_in_check_for_new():
    """验证 check_for_new 中连接正确打开和关闭。"""
    from impl.cdp_base import CDPBasedMonitor

    browser = MockBrowserAutomation()
    browser._js_results["default"] = json.dumps([])
    contacts = MockContactStore()

    class TestMonitor(CDPBasedMonitor):
        @property
        def platform_id(self): return "test"

        @property
        def inbox_url(self): return "http://test"

        def scrape_js(self): return "return []"

        async def _scroll_inbox(self, conn): return False

        def _load_last_state(self): return {"conversations": {}}

        def _save_state(self, conversations): pass

    monitor = TestMonitor(browser=browser, contacts=contacts)
    await monitor.check_for_new()

    assert browser.connect_count == 1
    assert browser.close_count == 1


# ── Orchestrator 冒烟测试 ──

@pytest.mark.asyncio
async def test_orchestrator_poll_detects_new_message():
    """验证 Orchestrator.poll_once 检测新消息并发送通知。"""
    from orchestrator import Orchestrator

    fake_msg = NewMessage(
        display_name="Alice",
        last_message="你好！",
        platform="instagram",
    )
    monitor = MockPlatformMonitor(fake_messages=[fake_msg])
    notifier = MockNotificationChannel()
    contacts = MockContactStore()
    contacts.add_contact("Alice", "Alice")
    suggestions = MockSuggestionEngine()
    relationships = MockRelationshipTracker()
    browser = MockBrowserAutomation()
    sender = MockPlatformSender()

    orch = Orchestrator(
        monitors={"instagram": monitor},
        senders={"instagram": sender},
        syncers={},
        notifier=notifier,
        suggestions=suggestions,
        relationships=relationships,
        contacts=contacts,
        browser=browser,
    )

    await orch.poll_once("instagram")

    assert len(notifier.notifications) == 1
    assert notifier.notifications[0].event_type == "new_message"
    assert notifier.notifications[0].contact_name == "Alice"
