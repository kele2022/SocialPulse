#!/usr/bin/env python3
"""test_ig_inbox.py -- 独立测试 IG 收件箱消息抓取。"""

import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import cdp_core
from impl.platforms.ig.scripts import SCRAPE_INBOX_JS, SCROLL_INBOX_JS


async def safe_nav_and_reconnect(url, wait=8):
    """导航到 URL，如果 WebSocket 断开则重新连接。"""
    conn = await cdp_core.connect()
    try:
        await cdp_core.cdp(conn, "Page.enable", {})
        await cdp_core.cdp(conn, "Page.navigate", {"url": url})
        await asyncio.sleep(wait)
        # 测试连接是否还活着
        await cdp_core.js(conn, "1+1")
        return conn
    except Exception:
        try:
            await conn.close()
        except Exception:
            pass
        # 重新连接（页面导航后 tab 仍在）
        await asyncio.sleep(2)
        return await cdp_core.connect()


async def main():
    print("=" * 50)
    print("Instagram 收件箱抓取测试")
    print("=" * 50)

    # 1. 导航到 IG inbox 并处理可能的断连
    print("\n[1] 导航到 https://www.instagram.com/direct/inbox/ ...")
    try:
        conn = await safe_nav_and_reconnect("https://www.instagram.com/direct/inbox/", wait=8)
    except Exception as e:
        print(f"  ❌ 连接/导航失败: {e}")
        return

    try:
        # 2. 检查当前 URL
        current_url = await cdp_core.js(conn, "window.location.href")
        print(f"  当前 URL: {current_url}")

        # 3. 截图
        shot_path = await cdp_core.screenshot(conn)
        print(f"  截图: {shot_path}")

        # 4. 检查登录状态
        login_check = await cdp_core.js(conn, """
        (function() {
            if (window.location.pathname.includes('/accounts/login')) return 'login_page';
            var buttons = document.querySelectorAll('div[role="button"]');
            if (buttons.length > 3) return 'logged_in_with_chats';
            var nav = document.querySelector('nav');
            if (nav) return 'logged_in_no_chats';
            return 'unknown';
        })()
        """)
        print(f"  登录状态: {login_check}")

        if login_check == "login_page":
            print("\n  ⚠️ 未登录 Instagram！请在 Chrome 中手动登录后重试。")
            return

        # 5. 执行收件箱抓取
        print("\n[2] 执行 SCRAPE_INBOX_JS...")
        raw = await cdp_core.js(conn, SCRAPE_INBOX_JS, timeout=15)

        if not raw:
            print("  ⚠️ 抓取结果为空")
            page_text = await cdp_core.js(conn, "document.body?.innerText?.substring(0, 500) || 'empty'")
            print(f"  页面文本预览: {page_text[:300] if page_text else 'N/A'}")
            return

        data = json.loads(raw)
        print(f"\n{'=' * 50}")
        print(f"抓取到 {len(data)} 个对话:")
        print(f"{'=' * 50}")

        for i, conv in enumerate(data, 1):
            name = conv.get("display_name", "?")
            msg = conv.get("last_message", "")
            sender = conv.get("snippet_sender", "?")
            time_str = conv.get("relative_time", "")
            thread_id = conv.get("thread_id", "")
            print(f"\n  [{i}] {name}")
            print(f"      最后消息: {msg[:60]}{'...' if len(msg) > 60 else ''}")
            print(f"      发送者: {sender} | 时间: {time_str} | thread_id: {thread_id}")

        # 6. 滚动测试
        print(f"\n[3] 尝试滚动收件箱...")
        scroll_result = await cdp_core.js(conn, SCROLL_INBOX_JS, timeout=5)
        print(f"  滚动结果: {scroll_result}")

        if scroll_result == "scrolled":
            await asyncio.sleep(2)
            raw2 = await cdp_core.js(conn, SCRAPE_INBOX_JS, timeout=15)
            if raw2:
                data2 = json.loads(raw2)
                new_names = {c.get("display_name") for c in data2} - {c.get("display_name") for c in data}
                if new_names:
                    print(f"  滚动后新增 {len(new_names)} 个对话: {new_names}")
                else:
                    print(f"  滚动后共 {len(data2)} 个对话（无新增）")

        print(f"\n✅ 测试完成")

    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
