"""tests/test_ig_unit.py -- IG + TK platform unit tests."""

import asyncio
import json
import pytest

from impl.platforms.ig.monitor import IGMonitor
from impl.platforms.ig.sender import IGSender
from impl.platforms.ig.scripts import SCRAPE_INBOX_JS
from impl.platforms.tiktok.monitor import TKMonitor
from impl.cdp_base import CDPBasedMonitor
from models import CheckResult, NewMessageKind
from tests.mocks import MockBrowserAutomation, MockContactStore


@pytest.fixture
def browser():
    return MockBrowserAutomation()


@pytest.fixture
def contacts():
    return MockContactStore()


class TestIGMonitor:
    def test_platform_id(self, browser, contacts):
        monitor = IGMonitor(browser=browser, contacts=contacts)
        assert monitor.platform_id == "instagram"

    def test_inbox_url(self, browser, contacts):
        monitor = IGMonitor(browser=browser, contacts=contacts)
        assert monitor.inbox_url == "https://www.instagram.com/direct/inbox/"

    def test_scrape_js_returns_string(self, browser, contacts):
        monitor = IGMonitor(browser=browser, contacts=contacts)
        js = monitor.scrape_js()
        assert isinstance(js, str)
        assert "display_name" in js

    def test_post_nav_wait(self, browser, contacts):
        monitor = IGMonitor(browser=browser, contacts=contacts)
        assert monitor.post_nav_wait() == 3.0

    @pytest.mark.asyncio
    async def test_check_for_new_detects_new_conversation(self, browser, contacts):
        """New conversation from 'them' should be detected as NEW_CONVERSATION."""
        conversations = [{"display_name": "Alice", "last_message": "Hi!",
                         "snippet_sender": "them", "relative_time": "1m",
                         "thread_url": "/direct/t/123/", "thread_id": "123"}]
        browser._js_results["default"] = json.dumps(conversations)

        monitor = IGMonitor(browser=browser, contacts=contacts)
        monitor._load_last_state = lambda: {"conversations": {}, "checked_at": ""}
        monitor._save_state = lambda x: None

        result = await monitor.check_for_new()
        assert result.login_ok
        assert len(result.new_messages) == 1
        assert result.new_messages[0].display_name == "Alice"
        assert result.new_messages[0].kind == NewMessageKind.NEW_CONVERSATION

    @pytest.mark.asyncio
    async def test_check_for_new_detects_message_change(self, browser, contacts):
        """Changed message from 'them' should be detected as NEW_MESSAGE."""
        conversations = [{"display_name": "Alice", "last_message": "New msg",
                         "snippet_sender": "them", "relative_time": "1m",
                         "thread_url": "/direct/t/123/", "thread_id": "123"}]
        browser._js_results["default"] = json.dumps(conversations)

        monitor = IGMonitor(browser=browser, contacts=contacts)
        last_state = {"conversations": {
            "/direct/t/123/": {"display_name": "Alice", "last_message": "Old msg",
                              "snippet_sender": "them"}
        }}
        monitor._load_last_state = lambda: last_state
        monitor._save_state = lambda x: None

        result = await monitor.check_for_new()
        assert len(result.new_messages) == 1
        assert result.new_messages[0].kind == NewMessageKind.NEW_MESSAGE

    @pytest.mark.asyncio
    async def test_check_for_new_ignores_own_messages(self, browser, contacts):
        """Messages from 'me' should be ignored (_detect_new filters snippet_sender)."""
        conversations = [{"display_name": "Alice", "last_message": "My reply",
                         "snippet_sender": "me", "relative_time": "1m",
                         "thread_url": "/direct/t/123/", "thread_id": "123"}]
        browser._js_results["default"] = json.dumps(conversations)

        monitor = IGMonitor(browser=browser, contacts=contacts)
        monitor._load_last_state = lambda: {"conversations": {}, "checked_at": ""}
        monitor._save_state = lambda x: None

        result = await monitor.check_for_new()
        assert len(result.new_messages) == 0

    @pytest.mark.asyncio
    async def test_empty_inbox_returns_error(self, browser, contacts):
        """Empty JS result should return error='...'."""
        browser._js_results["default"] = "[]"
        monitor = IGMonitor(browser=browser, contacts=contacts)
        monitor._load_last_state = lambda: {"conversations": {}, "checked_at": ""}
        monitor._save_state = lambda x: None
        result = await monitor.check_for_new()
        assert result.error == "收件箱为空"

    @pytest.mark.asyncio
    async def test_not_logged_in_returns_error(self, browser, contacts):
        """Login check failure returns error."""
        browser._login_ok = False
        browser._js_results["default"] = "[]"
        monitor = IGMonitor(browser=browser, contacts=contacts)
        result = await monitor.check_for_new()
        assert "登录" in result.error or "login" in result.error.lower()

    @pytest.mark.asyncio
    async def test_browser_not_ready_returns_error(self, browser, contacts):
        """Browser failure returns error."""
        browser._browser_ok = False
        monitor = IGMonitor(browser=browser, contacts=contacts)
        result = await monitor.check_for_new()
        assert result.error  # "浏览器未就绪"

    @pytest.mark.asyncio
    async def test_unchanged_message_not_reported(self, browser, contacts):
        """Same message as last state should not produce new_messages."""
        conversations = [{"display_name": "Alice", "last_message": "Same",
                         "snippet_sender": "them", "relative_time": "1m",
                         "thread_url": "/direct/t/123/", "thread_id": "123"}]
        browser._js_results["default"] = json.dumps(conversations)

        monitor = IGMonitor(browser=browser, contacts=contacts)
        last_state = {"conversations": {
            "/direct/t/123/": {"display_name": "Alice", "last_message": "Same",
                              "snippet_sender": "them"}
        }}
        monitor._load_last_state = lambda: last_state
        monitor._save_state = lambda x: None

        result = await monitor.check_for_new()
        assert len(result.new_messages) == 0


class TestIGSender:
    def test_platform_id(self, browser, contacts):
        sender = IGSender(browser=browser, contacts=contacts)
        assert sender.platform_id == "instagram"

    def test_inbox_url(self, browser, contacts):
        sender = IGSender(browser=browser, contacts=contacts)
        assert sender.inbox_url == "https://www.instagram.com/direct/inbox/"


class TestTKMonitor:
    def test_platform_id(self, browser, contacts):
        monitor = TKMonitor(browser=browser, contacts=contacts)
        assert monitor.platform_id == "tiktok"

    def test_inbox_url(self, browser, contacts):
        monitor = TKMonitor(browser=browser, contacts=contacts)
        assert monitor.inbox_url == "https://www.tiktok.com/messages"

    def test_post_nav_wait(self, browser, contacts):
        monitor = TKMonitor(browser=browser, contacts=contacts)
        assert monitor.post_nav_wait() == 2.0

    def test_scrape_js_returns_string(self, browser, contacts):
        monitor = TKMonitor(browser=browser, contacts=contacts)
        js = monitor.scrape_js()
        assert isinstance(js, str)


class TestCDPDetectNew:
    """Test CDPBasedMonitor._detect_new logic directly."""

    def _make_monitor(self, browser, contacts):
        return IGMonitor(browser=browser, contacts=contacts)

    def test_new_conversation_from_them(self, browser, contacts):
        from models import Conversation
        monitor = self._make_monitor(browser, contacts)
        convs = [Conversation(
            display_name="Bob", last_message="Hey",
            snippet_sender="them", thread_url="/direct/t/999/",
        )]
        result = monitor._detect_new(convs, {"conversations": {}})
        assert len(result) == 1
        assert result[0].kind == NewMessageKind.NEW_CONVERSATION

    def test_new_conversation_from_me_ignored(self, browser, contacts):
        from models import Conversation
        monitor = self._make_monitor(browser, contacts)
        convs = [Conversation(
            display_name="Bob", last_message="Hey",
            snippet_sender="me", thread_url="/direct/t/999/",
        )]
        result = monitor._detect_new(convs, {"conversations": {}})
        assert len(result) == 0

    def test_changed_message(self, browser, contacts):
        from models import Conversation
        monitor = self._make_monitor(browser, contacts)
        convs = [Conversation(
            display_name="Bob", last_message="New text",
            snippet_sender="them", thread_url="/direct/t/999/",
        )]
        old_state = {"conversations": {
            "/direct/t/999/": {"display_name": "Bob", "last_message": "Old text",
                              "snippet_sender": "them"}
        }}
        result = monitor._detect_new(convs, old_state)
        assert len(result) == 1
        assert result[0].kind == NewMessageKind.NEW_MESSAGE

    def test_uses_display_name_as_key_fallback(self, browser, contacts):
        """When thread_url is empty, display_name is used as key."""
        from models import Conversation
        monitor = self._make_monitor(browser, contacts)
        convs = [Conversation(
            display_name="Bob", last_message="Hey",
            snippet_sender="them", thread_url="",
        )]
        result = monitor._detect_new(convs, {"conversations": {}})
        assert len(result) == 1


class TestTKSyncerRunMode:
    """Test TKMessageSyncer.determine_run_mode with different sync states."""

    def test_first_run_no_state(self):
        from impl.platforms.tiktok.syncer import TKMessageSyncer
        from models import SyncMode
        import impl.platforms.tiktok.syncer as tk_syncer_mod

        browser = MockBrowserAutomation()
        contacts = MockContactStore()
        syncer = TKMessageSyncer(browser=browser, contacts=contacts)

        original = tk_syncer_mod._load_sync_state
        tk_syncer_mod._load_sync_state = lambda: {"last_global_sync_tiktok": ""}
        try:
            assert syncer.determine_run_mode() == SyncMode.FIRST_RUN
        finally:
            tk_syncer_mod._load_sync_state = original

    def test_normal_mode_recent(self):
        from impl.platforms.tiktok.syncer import TKMessageSyncer
        from models import SyncMode
        from datetime import datetime
        import impl.platforms.tiktok.syncer as tk_syncer_mod

        browser = MockBrowserAutomation()
        contacts = MockContactStore()
        syncer = TKMessageSyncer(browser=browser, contacts=contacts)

        original = tk_syncer_mod._load_sync_state
        now = datetime.now().isoformat()
        tk_syncer_mod._load_sync_state = lambda: {"last_global_sync_tiktok": now}
        try:
            assert syncer.determine_run_mode() == SyncMode.NORMAL
        finally:
            tk_syncer_mod._load_sync_state = original

    def test_recovery_light(self):
        from impl.platforms.tiktok.syncer import TKMessageSyncer
        from models import SyncMode
        from datetime import datetime, timedelta
        import impl.platforms.tiktok.syncer as tk_syncer_mod

        browser = MockBrowserAutomation()
        contacts = MockContactStore()
        syncer = TKMessageSyncer(browser=browser, contacts=contacts)

        original = tk_syncer_mod._load_sync_state
        two_hours_ago = (datetime.now() - timedelta(hours=2)).isoformat()
        tk_syncer_mod._load_sync_state = lambda: {"last_global_sync_tiktok": two_hours_ago}
        try:
            assert syncer.determine_run_mode() == SyncMode.RECOVERY_LIGHT
        finally:
            tk_syncer_mod._load_sync_state = original

    def test_recovery_deep(self):
        from impl.platforms.tiktok.syncer import TKMessageSyncer
        from models import SyncMode
        from datetime import datetime, timedelta
        import impl.platforms.tiktok.syncer as tk_syncer_mod

        browser = MockBrowserAutomation()
        contacts = MockContactStore()
        syncer = TKMessageSyncer(browser=browser, contacts=contacts)

        original = tk_syncer_mod._load_sync_state
        two_days_ago = (datetime.now() - timedelta(hours=48)).isoformat()
        tk_syncer_mod._load_sync_state = lambda: {"last_global_sync_tiktok": two_days_ago}
        try:
            assert syncer.determine_run_mode() == SyncMode.RECOVERY_DEEP
        finally:
            tk_syncer_mod._load_sync_state = original


class TestIGSyncerRunMode:
    """Test IGMessageSyncer.determine_run_mode with different sync states."""

    def test_first_run_no_state(self):
        from impl.platforms.ig.syncer import IGMessageSyncer
        from models import SyncMode
        import impl.platforms.ig.syncer as ig_syncer_mod

        browser = MockBrowserAutomation()
        contacts = MockContactStore()
        syncer = IGMessageSyncer(browser=browser, contacts=contacts)

        original = ig_syncer_mod._load_sync_state
        ig_syncer_mod._load_sync_state = lambda: {"last_global_sync": ""}
        try:
            assert syncer.determine_run_mode() == SyncMode.FIRST_RUN
        finally:
            ig_syncer_mod._load_sync_state = original

    def test_normal_mode_recent(self):
        from impl.platforms.ig.syncer import IGMessageSyncer
        from models import SyncMode
        from datetime import datetime
        import impl.platforms.ig.syncer as ig_syncer_mod

        browser = MockBrowserAutomation()
        contacts = MockContactStore()
        syncer = IGMessageSyncer(browser=browser, contacts=contacts)

        original = ig_syncer_mod._load_sync_state
        now = datetime.now().isoformat()
        ig_syncer_mod._load_sync_state = lambda: {"last_global_sync": now}
        try:
            assert syncer.determine_run_mode() == SyncMode.NORMAL
        finally:
            ig_syncer_mod._load_sync_state = original

    def test_recovery_deep(self):
        from impl.platforms.ig.syncer import IGMessageSyncer
        from models import SyncMode
        from datetime import datetime, timedelta
        import impl.platforms.ig.syncer as ig_syncer_mod

        browser = MockBrowserAutomation()
        contacts = MockContactStore()
        syncer = IGMessageSyncer(browser=browser, contacts=contacts)

        original = ig_syncer_mod._load_sync_state
        two_days_ago = (datetime.now() - timedelta(hours=48)).isoformat()
        ig_syncer_mod._load_sync_state = lambda: {"last_global_sync": two_days_ago}
        try:
            assert syncer.determine_run_mode() == SyncMode.RECOVERY_DEEP
        finally:
            ig_syncer_mod._load_sync_state = original
