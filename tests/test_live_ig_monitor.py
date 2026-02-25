"""tests/test_live_ig_monitor.py -- IG Monitor 真实浏览器测试。

需要 Chrome 以 --remote-debugging-port=9222 启动，且已登录 Instagram。
运行: python3 -m pytest tests/test_live_ig_monitor.py -v -s
"""
from __future__ import annotations

from unittest.mock import patch

import pytest
import pytest_asyncio

from impl.platforms.ig.monitor import IGMonitor
from models import Conversation

# 导入 live fixture
from tests.conftest_live import event_loop, real_browser, tmp_contacts  # noqa: F401


@pytest_asyncio.fixture
async def live_ig_monitor(real_browser, tmp_contacts):
    """用真实浏览器 + 临时 contacts 创建 IGMonitor，mock 掉状态读写。"""
    monitor = IGMonitor(browser=real_browser, contacts=tmp_contacts)
    empty_state = {"conversations": {}, "checked_at": ""}
    with patch.object(monitor, "_load_last_state", return_value=empty_state), \
         patch.object(monitor, "_save_state"):
        yield monitor


class TestIGMonitorLive:
    """IG 收件箱监控器真实浏览器测试。"""

    @pytest.mark.asyncio
    async def test_ig_monitor_platform_id(self, real_browser, tmp_contacts):
        """断言 platform_id == 'instagram'。"""
        monitor = IGMonitor(browser=real_browser, contacts=tmp_contacts)
        assert monitor.platform_id == "instagram"

    @pytest.mark.asyncio
    async def test_ig_monitor_check_for_new(self, live_ig_monitor):
        """调用 check_for_new()，断言 login_ok=True 且无 error。"""
        result = await live_ig_monitor.check_for_new()
        print(f"  check_for_new result: login_ok={result.login_ok}, "
              f"error={result.error!r}, new_messages={len(result.new_messages)}")
        assert result.login_ok is True, f"Login failed: {result.error}"
        assert result.error == ""

    @pytest.mark.asyncio
    async def test_ig_monitor_scrape_inbox(self, real_browser, tmp_contacts):
        """调用 scrape_inbox()，断言返回 list[Conversation]。"""
        monitor = IGMonitor(browser=real_browser, contacts=tmp_contacts)
        conversations = await monitor.scrape_inbox()
        print(f"  scrape_inbox returned {len(conversations)} conversations")
        assert isinstance(conversations, list)
        assert len(conversations) > 0, "收件箱为空，确认 IG 已登录且有对话"
        for conv in conversations:
            assert isinstance(conv, Conversation)
            assert conv.display_name, "display_name 不应为空"

    @pytest.mark.asyncio
    async def test_ig_monitor_scrape_inbox_full(self, real_browser, tmp_contacts):
        """调用 scrape_inbox_full(max_scrolls=2)，断言结果 >= scrape_inbox。"""
        monitor = IGMonitor(browser=real_browser, contacts=tmp_contacts)
        basic = await monitor.scrape_inbox()
        full = await monitor.scrape_inbox_full(max_scrolls=2)
        print(f"  basic={len(basic)}, full={len(full)}")
        assert len(full) >= len(basic), "scrape_inbox_full 结果应 >= scrape_inbox"

    @pytest.mark.asyncio
    async def test_ig_monitor_conversations_have_required_fields(
        self, real_browser, tmp_contacts
    ):
        """检查 Conversation 的 display_name/last_message/snippet_sender 非空。"""
        monitor = IGMonitor(browser=real_browser, contacts=tmp_contacts)
        conversations = await monitor.scrape_inbox()
        assert len(conversations) > 0
        conv = conversations[0]
        print(f"  First conv: name={conv.display_name!r}, "
              f"msg={conv.last_message!r}, sender={conv.snippet_sender!r}")
        assert conv.display_name, "display_name 不应为空"
        assert conv.last_message, "last_message 不应为空"
        assert conv.snippet_sender, "snippet_sender 不应为空"
