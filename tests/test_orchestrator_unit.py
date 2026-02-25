"""tests/test_orchestrator_unit.py -- Orchestrator unit tests."""

import asyncio
import pytest

from orchestrator import Orchestrator
from models import (
    CheckResult, NewMessage, NewMessageKind, SendResult,
    SyncMode, UserAction,
)
from tests.mocks import (
    MockBrowserAutomation, MockContactStore, MockMessageSyncer,
    MockNotificationChannel, MockPlatformMonitor, MockPlatformSender,
    MockRelationshipTracker, MockSuggestionEngine,
)


@pytest.fixture
def make_orchestrator():
    """Factory to create Orchestrator with configurable mocks."""
    def _make(fake_messages=None, login_ok=True, error=None):
        monitor = MockPlatformMonitor(fake_messages=fake_messages or [])
        if error:
            async def error_check():
                return CheckResult(error=error)
            monitor.check_for_new = error_check

        sender = MockPlatformSender()
        syncer = MockMessageSyncer()
        notifier = MockNotificationChannel()
        suggestions = MockSuggestionEngine()
        relationships = MockRelationshipTracker()
        contacts = MockContactStore()
        browser = MockBrowserAutomation()

        orch = Orchestrator(
            monitors={"instagram": monitor},
            senders={"instagram": sender},
            syncers={"instagram": syncer},
            notifier=notifier,
            suggestions=suggestions,
            relationships=relationships,
            contacts=contacts,
            browser=browser,
        )
        return orch, {
            "monitor": monitor, "sender": sender, "syncer": syncer,
            "notifier": notifier, "contacts": contacts,
            "suggestions": suggestions, "relationships": relationships,
        }
    return _make


class TestPollOnce:
    @pytest.mark.asyncio
    async def test_error_count_increments(self, make_orchestrator):
        """Error from monitor increments error count."""
        orch, deps = make_orchestrator(error="some error")
        await orch.poll_once("instagram")
        assert orch._error_counts.get("instagram") == 1
        await orch.poll_once("instagram")
        assert orch._error_counts.get("instagram") == 2

    @pytest.mark.asyncio
    async def test_error_count_resets_on_success(self, make_orchestrator):
        """Successful poll resets error count to 0."""
        orch, deps = make_orchestrator(error="some error")
        await orch.poll_once("instagram")
        assert orch._error_counts["instagram"] == 1

        # Make it succeed
        async def ok_check():
            return CheckResult(login_ok=True, new_messages=())
        deps["monitor"].check_for_new = ok_check
        await orch.poll_once("instagram")
        assert orch._error_counts["instagram"] == 0

    @pytest.mark.asyncio
    async def test_login_expired_sends_system_message(self, make_orchestrator):
        """Error containing '登录' triggers a system message."""
        orch, deps = make_orchestrator(error="未登录")
        await orch.poll_once("instagram")
        assert len(deps["notifier"].system_messages) == 1
        assert "登录" in deps["notifier"].system_messages[0]

    @pytest.mark.asyncio
    async def test_login_error_english(self, make_orchestrator):
        """Error containing 'login' (lowercase match) also triggers system message."""
        orch, deps = make_orchestrator(error="Login expired")
        await orch.poll_once("instagram")
        assert len(deps["notifier"].system_messages) == 1

    @pytest.mark.asyncio
    async def test_non_login_error_no_system_message(self, make_orchestrator):
        """Non-login error should NOT send system message."""
        orch, deps = make_orchestrator(error="network timeout")
        await orch.poll_once("instagram")
        assert len(deps["notifier"].system_messages) == 0
        assert orch._error_counts["instagram"] == 1

    @pytest.mark.asyncio
    async def test_new_messages_trigger_deep_sync(self, make_orchestrator):
        """New messages should trigger syncer.sync_conversation."""
        msg = NewMessage(
            display_name="Alice",
            last_message="Hi!",
            thread_url="/direct/t/123/",
            thread_id="123",
            platform="instagram",
        )
        orch, deps = make_orchestrator(fake_messages=[msg])
        await orch.poll_once("instagram")
        # MockMessageSyncer records calls as dicts with display_name key
        assert len(deps["syncer"].sync_calls) == 1
        assert deps["syncer"].sync_calls[0]["display_name"] == "Alice"

    @pytest.mark.asyncio
    async def test_new_messages_notify(self, make_orchestrator):
        """New messages should trigger notification."""
        msg = NewMessage(
            display_name="Alice",
            last_message="Hi!",
            thread_url="/direct/t/123/",
            thread_id="123",
            platform="instagram",
        )
        orch, deps = make_orchestrator(fake_messages=[msg])
        await orch.poll_once("instagram")
        assert len(deps["notifier"].notifications) == 1
        event = deps["notifier"].notifications[0]
        assert event.event_type == "new_message"
        assert event.contact_name == "Alice"

    @pytest.mark.asyncio
    async def test_no_new_messages_no_sync(self, make_orchestrator):
        """Empty new_messages should not trigger any sync."""
        orch, deps = make_orchestrator(fake_messages=[])
        await orch.poll_once("instagram")
        assert len(deps["syncer"].sync_calls) == 0

    @pytest.mark.asyncio
    async def test_deep_sync_limited_per_poll(self, make_orchestrator):
        """Deep sync is limited to deep_sync_max_per_poll (default 2)."""
        msgs = [
            NewMessage(display_name=f"User{i}", last_message=f"msg{i}",
                      platform="instagram")
            for i in range(5)
        ]
        orch, deps = make_orchestrator(fake_messages=msgs)
        await orch.poll_once("instagram")
        # CONFIG["deep_sync_max_per_poll"] defaults to 2
        assert len(deps["syncer"].sync_calls) == 2


class TestReplyConsumer:
    @pytest.mark.asyncio
    async def test_routes_reply_to_sender(self, make_orchestrator):
        """Reply action should route to the correct platform sender."""
        orch, deps = make_orchestrator()
        deps["contacts"].add_contact("alice", platform="instagram")

        action = UserAction(
            action="reply",
            contact="alice",
            message="hello!",
            extra=(("chat_id", "123"),),
        )
        deps["notifier"].enqueue_action(action)

        # Process one action then stop
        orch._running = True
        action_result = await deps["notifier"].get_pending_action(timeout=0.5)
        assert action_result is not None
        assert action_result.action == "reply"

        platform_id = orch._resolve_platform(action_result.contact)
        sender = orch.senders.get(platform_id)
        result = await sender.reply_to(action_result.contact, action_result.message)
        assert result.success
        assert deps["sender"].sent == [("alice", "hello!")]


class TestResolvePlatform:
    def test_default_platform(self, make_orchestrator):
        """Unknown contact defaults to first monitor platform."""
        orch, deps = make_orchestrator()
        platform = orch._resolve_platform("unknown_user")
        assert platform == "instagram"

    def test_finds_existing_contact(self, make_orchestrator):
        """Should find platform for known contact."""
        orch, deps = make_orchestrator()
        deps["contacts"].add_contact("alice", platform="instagram")
        platform = orch._resolve_platform("alice")
        assert platform == "instagram"

    def test_multi_platform_resolution(self):
        """With multiple platforms, should resolve to the correct one."""
        monitor_ig = MockPlatformMonitor()
        monitor_tk = MockPlatformMonitor()
        contacts = MockContactStore()
        contacts.add_contact("bob", platform="tiktok")

        orch = Orchestrator(
            monitors={"instagram": monitor_ig, "tiktok": monitor_tk},
            senders={"instagram": MockPlatformSender(), "tiktok": MockPlatformSender()},
            syncers={},
            notifier=MockNotificationChannel(),
            suggestions=MockSuggestionEngine(),
            relationships=MockRelationshipTracker(),
            contacts=contacts,
            browser=MockBrowserAutomation(),
        )
        assert orch._resolve_platform("bob") == "tiktok"


class TestStartupSync:
    @pytest.mark.asyncio
    async def test_dispatches_first_run(self, make_orchestrator):
        """FIRST_RUN mode should call first_run_sync."""
        orch, deps = make_orchestrator()
        deps["syncer"].run_mode = SyncMode.FIRST_RUN

        first_run_called = False
        original_fn = deps["syncer"].first_run_sync

        async def track_first_run(notify_callback=None):
            nonlocal first_run_called
            first_run_called = True
            return await original_fn(notify_callback)
        deps["syncer"].first_run_sync = track_first_run

        await orch.startup_sync()
        assert first_run_called

    @pytest.mark.asyncio
    async def test_dispatches_recovery_light(self, make_orchestrator):
        """RECOVERY_LIGHT mode should call recovery_sync."""
        orch, deps = make_orchestrator()
        deps["syncer"].run_mode = SyncMode.RECOVERY_LIGHT

        recovery_called = False
        recovery_mode_arg = None
        original_fn = deps["syncer"].recovery_sync

        async def track_recovery(mode=SyncMode.RECOVERY_LIGHT, notify_callback=None):
            nonlocal recovery_called, recovery_mode_arg
            recovery_called = True
            recovery_mode_arg = mode
            return await original_fn(mode, notify_callback)
        deps["syncer"].recovery_sync = track_recovery

        await orch.startup_sync()
        assert recovery_called
        assert recovery_mode_arg == SyncMode.RECOVERY_LIGHT

    @pytest.mark.asyncio
    async def test_dispatches_recovery_deep(self, make_orchestrator):
        """RECOVERY_DEEP mode should call recovery_sync with RECOVERY_DEEP."""
        orch, deps = make_orchestrator()
        deps["syncer"].run_mode = SyncMode.RECOVERY_DEEP

        recovery_mode_arg = None
        original_fn = deps["syncer"].recovery_sync

        async def track_recovery(mode=SyncMode.RECOVERY_LIGHT, notify_callback=None):
            nonlocal recovery_mode_arg
            recovery_mode_arg = mode
            return await original_fn(mode, notify_callback)
        deps["syncer"].recovery_sync = track_recovery

        await orch.startup_sync()
        assert recovery_mode_arg == SyncMode.RECOVERY_DEEP

    @pytest.mark.asyncio
    async def test_normal_mode_no_sync(self, make_orchestrator):
        """NORMAL mode should skip startup sync (no first_run or recovery called)."""
        orch, deps = make_orchestrator()
        deps["syncer"].run_mode = SyncMode.NORMAL

        first_run_called = False
        recovery_called = False

        async def track_first(notify_callback=None):
            nonlocal first_run_called
            first_run_called = True
            return {"synced": 0, "total_messages": 0}

        async def track_recovery(mode=SyncMode.RECOVERY_LIGHT, notify_callback=None):
            nonlocal recovery_called
            recovery_called = True
            return {"synced": 0, "total_messages": 0}

        deps["syncer"].first_run_sync = track_first
        deps["syncer"].recovery_sync = track_recovery

        await orch.startup_sync()
        assert not first_run_called
        assert not recovery_called

    @pytest.mark.asyncio
    async def test_startup_sync_handles_error(self, make_orchestrator):
        """Exception in syncer should not crash startup_sync."""
        orch, deps = make_orchestrator()
        deps["syncer"].run_mode = SyncMode.FIRST_RUN

        async def exploding_sync(notify_callback=None):
            raise RuntimeError("boom")
        deps["syncer"].first_run_sync = exploding_sync

        # Should not raise
        await orch.startup_sync()


class TestOrchestratorStop:
    def test_stop_sets_running_false(self, make_orchestrator):
        orch, _ = make_orchestrator()
        assert orch._running is True
        orch.stop()
        assert orch._running is False
