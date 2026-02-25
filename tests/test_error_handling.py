"""tests/test_error_handling.py -- 错误处理单元测试。"""

import asyncio
import pytest

from impl.platforms.ig.monitor import IGMonitor
from impl.platforms.ig.sender import IGSender
from tests.mocks import MockBrowserAutomation, MockContactStore


@pytest.fixture
def browser():
    return MockBrowserAutomation()


@pytest.fixture
def contacts():
    return MockContactStore()


class TestMonitorErrorHandling:
    @pytest.mark.asyncio
    async def test_browser_not_ready(self, browser, contacts):
        """Browser not ready returns error CheckResult."""
        browser._browser_ok = False
        monitor = IGMonitor(browser=browser, contacts=contacts)
        result = await monitor.check_for_new()
        assert result.error == "浏览器未就绪"
        assert not result.login_ok

    @pytest.mark.asyncio
    async def test_login_failed(self, browser, contacts):
        """Login check failure returns appropriate error."""
        browser._login_ok = False
        monitor = IGMonitor(browser=browser, contacts=contacts)
        result = await monitor.check_for_new()
        assert result.error == "未登录"
        assert not result.login_ok

    @pytest.mark.asyncio
    async def test_js_returns_invalid_json(self, browser, contacts):
        """Invalid JSON from JS should be handled gracefully."""
        browser._js_results["default"] = "not valid json{{"
        monitor = IGMonitor(browser=browser, contacts=contacts)
        result = await monitor.check_for_new()
        # _scrape_with_connection catches JSONDecodeError -> returns [] -> "收件箱为空"
        assert result.error == "收件箱为空"

    @pytest.mark.asyncio
    async def test_js_returns_none(self, browser, contacts):
        """None from JS should return empty inbox error."""
        browser._js_results["default"] = None
        monitor = IGMonitor(browser=browser, contacts=contacts)
        result = await monitor.check_for_new()
        assert result.error == "收件箱为空"

    @pytest.mark.asyncio
    async def test_js_returns_empty_array(self, browser, contacts):
        """Empty JSON array should return empty inbox error."""
        browser._js_results["default"] = "[]"
        monitor = IGMonitor(browser=browser, contacts=contacts)
        result = await monitor.check_for_new()
        assert result.error == "收件箱为空"

    @pytest.mark.asyncio
    async def test_monitor_connect_exception_returns_error(self, browser, contacts):
        """Exception during connect should return CheckResult with error."""
        monitor = IGMonitor(browser=browser, contacts=contacts)

        async def bad_connect(target_id=None):
            raise ConnectionError("test connect error")
        browser.connect = bad_connect

        result = await monitor.check_for_new()
        assert "test connect error" in result.error

    @pytest.mark.asyncio
    async def test_monitor_lock_released_on_exception(self, browser, contacts):
        """Lock should be released even when exception occurs."""
        monitor = IGMonitor(browser=browser, contacts=contacts)

        async def bad_connect(target_id=None):
            raise ConnectionError("test error")
        browser.connect = bad_connect

        result = await monitor.check_for_new()
        assert result.error  # Should have an error

        # Lock should be released - we can verify it's not locked
        lock = browser._get_lock("instagram")
        assert not lock.locked()

    @pytest.mark.asyncio
    async def test_monitor_lock_released_on_browser_not_ready(self, browser, contacts):
        """Lock released even on early return (browser not ready)."""
        browser._browser_ok = False
        monitor = IGMonitor(browser=browser, contacts=contacts)
        await monitor.check_for_new()

        lock = browser._get_lock("instagram")
        assert not lock.locked()


class TestSenderErrorHandling:
    @pytest.mark.asyncio
    async def test_sender_connect_exception(self, browser, contacts):
        """Connect exception returns SendResult(success=False)."""
        sender = IGSender(browser=browser, contacts=contacts)

        async def bad_connect(target_id=None):
            raise ConnectionError("test error")
        browser.connect = bad_connect

        result = await sender.reply_to("alice", "hello")
        assert not result.success
        assert "test error" in result.error

    @pytest.mark.asyncio
    async def test_sender_lock_released_on_exception(self, browser, contacts):
        """Sender lock should be released even on exception."""
        sender = IGSender(browser=browser, contacts=contacts)

        async def bad_connect(target_id=None):
            raise ConnectionError("test error")
        browser.connect = bad_connect

        await sender.reply_to("alice", "hello")

        lock = browser._get_lock("instagram")
        assert not lock.locked()
