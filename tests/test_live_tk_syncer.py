"""tests/test_live_tk_syncer.py -- TK Syncer 真实浏览器测试。

需要 Chrome 以 --remote-debugging-port=9222 启动，且已登录 TikTok。
运行: python3 -m pytest tests/test_live_tk_syncer.py -v -s
"""
from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest

from impl.platforms.tiktok.syncer import TKMessageSyncer
from models import SyncMode, SyncResult

# 导入 live fixture
from tests.conftest_live import (  # noqa: F401
    event_loop, real_browser, tmp_contacts, tk_contact_name,
)


class TestTKSyncerLive:
    """TK 消息同步器真实浏览器测试。"""

    @pytest.mark.asyncio
    async def test_tk_syncer_determine_run_mode(self, real_browser, tmp_contacts):
        """调用 determine_run_mode()，断言返回有效 SyncMode。"""
        syncer = TKMessageSyncer(browser=real_browser, contacts=tmp_contacts)
        with patch(
            "impl.platforms.tiktok.syncer._load_sync_state",
            return_value={
                "last_global_sync": "",
                "last_global_sync_tiktok": "",
                "conversations": {},
            },
        ):
            mode = syncer.determine_run_mode()
        print(f"  run_mode = {mode}")
        assert isinstance(mode, SyncMode)
        assert mode in (
            SyncMode.FIRST_RUN,
            SyncMode.NORMAL,
            SyncMode.RECOVERY_LIGHT,
            SyncMode.RECOVERY_DEEP,
        )

    @pytest.mark.asyncio
    async def test_tk_syncer_sync_conversation(
        self, real_browser, tmp_contacts, tk_contact_name
    ):
        """sync_conversation(name, max_scrolls=1)，断言 success + total_scraped > 0。"""
        # 预热: 确保 TK 消息页面已加载
        conn = await real_browser.connect()
        try:
            await real_browser.navigate(conn, "https://www.tiktok.com/messages", 5)
            await asyncio.sleep(5)
        finally:
            await conn.close()

        syncer = TKMessageSyncer(browser=real_browser, contacts=tmp_contacts)
        result = await syncer.sync_conversation(
            tk_contact_name, max_scrolls=1, max_messages=50, timeout=60,
        )
        print(f"  sync result: success={result.success}, "
              f"total_scraped={result.total_scraped}, "
              f"new_messages={result.new_messages}, "
              f"error={result.error!r}")
        assert isinstance(result, SyncResult)
        assert result.success is True, f"Sync failed: {result.error}"
        assert result.total_scraped > 0, "应该至少抓取到一些消息"

    @pytest.mark.asyncio
    async def test_tk_syncer_messages_stored(
        self, real_browser, tmp_contacts, tk_contact_name
    ):
        """同步后检查 tmp_contacts 中是否有消息。"""
        # 预热: 确保 TK 消息页面已加载
        conn = await real_browser.connect()
        try:
            await real_browser.navigate(conn, "https://www.tiktok.com/messages", 5)
            await asyncio.sleep(5)
        finally:
            await conn.close()

        syncer = TKMessageSyncer(browser=real_browser, contacts=tmp_contacts)
        result = await syncer.sync_conversation(
            tk_contact_name, max_scrolls=1, max_messages=50, timeout=60,
        )
        assert result.success, f"Sync failed: {result.error}"

        messages = tmp_contacts.get_messages(
            tk_contact_name, limit=100, platform="tiktok"
        )
        print(f"  Stored {len(messages)} messages for {tk_contact_name!r}")
        assert len(messages) > 0, "同步后 contacts 中应有消息"

        msg = messages[0]
        print(f"  Sample message: sender={msg.sender!r}, content={msg.content[:50]!r}")
        assert msg.sender, "sender 不应为空"
        assert msg.content, "content 不应为空"
