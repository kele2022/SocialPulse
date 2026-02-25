"""tests/test_live_ig_syncer.py -- IG Syncer 真实浏览器测试。

需要 Chrome 以 --remote-debugging-port=9222 启动，且已登录 Instagram。
运行: python3 -m pytest tests/test_live_ig_syncer.py -v -s
"""
from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest

from impl.platforms.ig.syncer import IGMessageSyncer
from models import SyncMode, SyncResult

# 导入 live fixture
from tests.conftest_live import (  # noqa: F401
    event_loop, real_browser, tmp_contacts, ig_contact_name,
)


class TestIGSyncerLive:
    """IG 消息同步器真实浏览器测试。"""

    @pytest.mark.asyncio
    async def test_ig_syncer_determine_run_mode(self, real_browser, tmp_contacts):
        """调用 determine_run_mode()，断言返回有效 SyncMode。"""
        syncer = IGMessageSyncer(browser=real_browser, contacts=tmp_contacts)
        with patch(
            "impl.platforms.ig.syncer._load_sync_state",
            return_value={"last_global_sync": "", "conversations": {}},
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
    async def test_ig_syncer_sync_conversation(
        self, real_browser, tmp_contacts, ig_contact_name
    ):
        """sync_conversation(name, max_scrolls=1)，断言 success + total_scraped > 0。"""
        syncer = IGMessageSyncer(browser=real_browser, contacts=tmp_contacts)
        result = await syncer.sync_conversation(
            ig_contact_name, max_scrolls=1, max_messages=50, timeout=60,
        )
        print(f"  sync result: success={result.success}, "
              f"total_scraped={result.total_scraped}, "
              f"new_messages={result.new_messages}, "
              f"error={result.error!r}")
        assert isinstance(result, SyncResult)
        assert result.success is True, f"Sync failed: {result.error}"
        assert result.total_scraped > 0, "应该至少抓取到一些消息"

    @pytest.mark.asyncio
    async def test_ig_syncer_messages_stored(
        self, real_browser, tmp_contacts, ig_contact_name
    ):
        """同步后检查 tmp_contacts 中是否有消息。"""
        # 预热: 确保 IG 收件箱已加载
        conn = await real_browser.connect()
        try:
            await real_browser.navigate(
                conn, "https://www.instagram.com/direct/inbox/", 5
            )
            await real_browser.dismiss_popups(conn)
            await asyncio.sleep(10)
        finally:
            await conn.close()

        syncer = IGMessageSyncer(browser=real_browser, contacts=tmp_contacts)
        result = await syncer.sync_conversation(
            ig_contact_name, max_scrolls=1, max_messages=50, timeout=60,
        )
        assert result.success, f"Sync failed: {result.error}"

        messages = tmp_contacts.get_messages(ig_contact_name, limit=100)
        print(f"  Stored {len(messages)} messages for {ig_contact_name!r}")
        assert len(messages) > 0, "同步后 contacts 中应有消息"

        msg = messages[0]
        print(f"  Sample message: sender={msg.sender!r}, content={msg.content[:50]!r}")
        assert msg.sender, "sender 不应为空"
        assert msg.content, "content 不应为空"

    @pytest.mark.asyncio
    async def test_ig_syncer_scrape_thread_messages(
        self, real_browser, tmp_contacts, ig_contact_name
    ):
        """进入对话后调用 _parse_thread_messages，断言返回消息列表。"""
        syncer = IGMessageSyncer(browser=real_browser, contacts=tmp_contacts)
        conn = await real_browser.connect()
        try:
            # 带重试的导航 + 点击
            clicked = False
            for attempt in range(3):
                await real_browser.navigate(
                    conn, "https://www.instagram.com/direct/inbox/", 5
                )
                await real_browser.dismiss_popups(conn)
                await asyncio.sleep(10 + attempt * 5)
                clicked = await syncer._click_conversation(conn, ig_contact_name)
                if clicked:
                    break
            assert clicked, f"无法点击对话: {ig_contact_name}"

            messages = await syncer._parse_thread_messages(conn)
            print(f"  Parsed {len(messages)} thread messages")
            assert isinstance(messages, list)
            assert len(messages) > 0, "对话中应有消息"

            msg = messages[0]
            assert "sender" in msg, "消息应包含 sender 字段"
            assert "content" in msg, "消息应包含 content 字段"
            print(f"  Sample: sender={msg['sender']!r}, content={msg['content'][:50]!r}")
        finally:
            await real_browser.navigate(
                conn, "https://www.instagram.com/direct/inbox/", 5
            )
            await conn.close()
