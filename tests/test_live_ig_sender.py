"""tests/test_live_ig_sender.py -- IG Sender 真实浏览器测试。

需要 Chrome 以 --remote-debugging-port=9222 启动，且已登录 Instagram。
运行: python3 -m pytest tests/test_live_ig_sender.py -v -s
"""
from __future__ import annotations

import asyncio

import pytest

from impl.platforms.ig.sender import IGSender

# 导入 live fixture
from tests.conftest_live import (  # noqa: F401
    event_loop, real_browser, tmp_contacts, ig_contact_name,
)

IG_INBOX = "https://www.instagram.com/direct/inbox/"


async def _navigate_and_click(browser, sender, conn, contact_name, retries=3):
    """导航到 IG 收件箱并尝试点击联系人，带重试。"""
    for attempt in range(retries):
        await browser.navigate(conn, IG_INBOX, 5)
        await browser.dismiss_popups(conn)
        await asyncio.sleep(10 + attempt * 5)  # 10s, 15s, 20s
        result = sender._find_and_click_contact(conn, contact_name)
        if asyncio.iscoroutine(result) or asyncio.isfuture(result):
            result = await result
        if result.get("success"):
            return result
    return result


class TestIGSenderLive:
    """IG 消息发送器真实浏览器测试。"""

    @pytest.mark.asyncio
    async def test_ig_sender_platform_id(self, real_browser, tmp_contacts):
        """断言 platform_id == 'instagram'。"""
        sender = IGSender(browser=real_browser, contacts=tmp_contacts)
        assert sender.platform_id == "instagram"

    @pytest.mark.asyncio
    async def test_ig_sender_find_contact(
        self, real_browser, tmp_contacts, ig_contact_name
    ):
        """在收件箱中查找并点击联系人，断言 success。"""
        sender = IGSender(browser=real_browser, contacts=tmp_contacts)
        conn = await real_browser.connect()
        try:
            result = await _navigate_and_click(
                real_browser, sender, conn, ig_contact_name
            )
            print(f"  find_contact result: {result}")
            assert result.get("success") is True, (
                f"Failed to find contact {ig_contact_name!r}: {result}"
            )
        finally:
            await real_browser.navigate(conn, IG_INBOX, 4)
            await conn.close()

    @pytest.mark.asyncio
    async def test_ig_sender_focus_input(
        self, real_browser, tmp_contacts, ig_contact_name
    ):
        """进入对话后执行 FOCUS_INPUT_JS，断言输入框聚焦成功。"""
        import cdp_core
        from impl.platforms.ig.scripts import FOCUS_INPUT_JS

        sender = IGSender(browser=real_browser, contacts=tmp_contacts)
        conn = await real_browser.connect()
        try:
            click_result = await _navigate_and_click(
                real_browser, sender, conn, ig_contact_name
            )
            assert click_result.get("success"), "先要成功点击联系人"
            await asyncio.sleep(3)

            focused = await cdp_core.js(conn, FOCUS_INPUT_JS)
            print(f"  focus_input result: {focused}")
            assert focused, "输入框聚焦失败"
        finally:
            await real_browser.navigate(conn, IG_INBOX, 4)
            await conn.close()

    @pytest.mark.asyncio
    async def test_ig_sender_nonexistent_contact(self, real_browser, tmp_contacts):
        """查找不存在的用户，断言 success=False。"""
        sender = IGSender(browser=real_browser, contacts=tmp_contacts)
        conn = await real_browser.connect()
        try:
            await real_browser.navigate(
                conn, "https://www.instagram.com/direct/inbox/", 5
            )
            await real_browser.dismiss_popups(conn)
            await asyncio.sleep(15)

            result = await sender._find_and_click_contact(
                conn, "__nonexistent_user_xyz_12345__"
            )
            print(f"  nonexistent contact result: {result}")
            assert result.get("success") is False, "不存在的用户不应返回 success=True"
            available = result.get("available", [])
            print(f"  available contacts: {available[:5]}...")
        finally:
            await real_browser.navigate(
                conn, "https://www.instagram.com/direct/inbox/", 4
            )
            await conn.close()

    @pytest.mark.asyncio
    async def test_ig_sender_reply_to(
        self, real_browser, tmp_contacts, ig_contact_name
    ):
        """调用 reply_to() 给联系人发送一条真实问好消息，断言 success。"""
        from models import SendResult

        sender = IGSender(browser=real_browser, contacts=tmp_contacts)
        msg = "[test] Hi! This is an automated greeting."
        print(f"  Sending to {ig_contact_name!r}: {msg!r}")

        result = await sender.reply_to(ig_contact_name, msg)
        print(f"  reply_to result: success={result.success}, "
              f"via={result.via!r}, error={result.error!r}")
        assert isinstance(result, SendResult)
        assert result.success is True, f"发送失败: {result.error}"
        assert result.contact == ig_contact_name
