#!/usr/bin/env python3
"""test_tiktok_sender_syncer.py -- 测试 TikTok Sender + Syncer 功能。"""

import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import cdp_core
from impl.platforms.tiktok.scripts import (
    FIND_CONTACT_JS, FOCUS_INPUT_JS, SCRAPE_INBOX_JS,
    SCROLL_UP_JS, THREAD_SCRAPE_JS,
)


async def safe_connect(url, wait=8):
    """导航并处理断连。"""
    conn = await cdp_core.connect()
    try:
        await cdp_core.cdp(conn, "Page.enable", {})
        await cdp_core.cdp(conn, "Page.navigate", {"url": url})
        await asyncio.sleep(wait)
        await cdp_core.js(conn, "1+1")
        return conn
    except Exception:
        try:
            await conn.close()
        except Exception:
            pass
        await asyncio.sleep(2)
        return await cdp_core.connect()


async def test_sender(conn):
    """测试 Sender 功能：查找联系人 + 聚焦输入框。"""
    print("\n" + "=" * 50)
    print("测试 Sender 功能")
    print("=" * 50)

    # 1. 先抓取收件箱获取联系人名
    print("\n[S1] 抓取收件箱获取联系人列表...")
    raw = await cdp_core.js(conn, SCRAPE_INBOX_JS, timeout=15)
    if not raw:
        print("  ❌ 收件箱为空")
        return False

    data = json.loads(raw)
    if not data:
        print("  ❌ 无对话")
        return False

    first_contact = data[0].get("display_name", "")
    print(f"  找到 {len(data)} 个对话，将测试点击第一个: {first_contact}")

    # 2. 测试 FIND_CONTACT_JS
    print(f"\n[S2] 执行 FIND_CONTACT_JS 查找 '{first_contact}'...")
    doc_result = await cdp_core.cdp(conn, "Runtime.evaluate", {
        "expression": "document",
        "returnByValue": False,
    })
    object_id = doc_result.get("result", {}).get("objectId")
    if not object_id:
        print("  ❌ 无法获取 document objectId")
        return False

    result = await cdp_core.cdp(conn, "Runtime.callFunctionOn", {
        "objectId": object_id,
        "functionDeclaration": FIND_CONTACT_JS,
        "arguments": [{"value": first_contact}],
        "returnByValue": True,
    })

    try:
        click_data = json.loads(result.get("result", {}).get("value", "{}"))
    except (json.JSONDecodeError, TypeError):
        click_data = {}

    print(f"  结果: {click_data}")

    if not click_data.get("success"):
        print("  ❌ 联系人点击失败")
        return False

    print(f"  ✅ 成功点击联系人: {click_data.get('matched')}")

    # 3. 等待对话加载
    print("\n[S3] 等待对话加载 (3s)...")
    await asyncio.sleep(3)

    shot = await cdp_core.screenshot(conn)
    print(f"  截图: {shot}")

    # 4. 测试 FOCUS_INPUT_JS
    print("\n[S4] 执行 FOCUS_INPUT_JS 聚焦输入框...")
    focused = await cdp_core.js(conn, FOCUS_INPUT_JS, timeout=5)
    print(f"  结果: {focused}")

    if focused:
        print(f"  ✅ 输入框聚焦成功 (类型: {focused})")
    else:
        print("  ⚠️ 未找到输入框（可能是非好友限制）")

    # 5. 测试不存在的联系人
    print("\n[S5] 测试查找不存在的联系人 'nonexistent_user_12345'...")
    # 先回到收件箱
    await cdp_core.cdp(conn, "Page.navigate", {"url": "https://www.tiktok.com/messages"})
    await asyncio.sleep(5)

    # 重新获取 document objectId
    doc_result = await cdp_core.cdp(conn, "Runtime.evaluate", {
        "expression": "document",
        "returnByValue": False,
    })
    object_id = doc_result.get("result", {}).get("objectId")

    result = await cdp_core.cdp(conn, "Runtime.callFunctionOn", {
        "objectId": object_id,
        "functionDeclaration": FIND_CONTACT_JS,
        "arguments": [{"value": "nonexistent_user_12345"}],
        "returnByValue": True,
    })
    try:
        miss_data = json.loads(result.get("result", {}).get("value", "{}"))
    except (json.JSONDecodeError, TypeError):
        miss_data = {}

    print(f"  结果: {miss_data}")
    if not miss_data.get("success"):
        avail = miss_data.get("available", [])
        print(f"  ✅ 正确返回未找到，可用联系人: {avail}")
    else:
        print("  ⚠️ 意外匹配到了")

    return True


async def test_syncer(conn):
    """测试 Syncer 功能：点击对话 + 抓取消息 + 向上滚动。"""
    print("\n" + "=" * 50)
    print("测试 Syncer 功能")
    print("=" * 50)

    # 1. 确保在收件箱
    print("\n[Y1] 导航到收件箱...")
    await cdp_core.cdp(conn, "Page.navigate", {"url": "https://www.tiktok.com/messages"})
    await asyncio.sleep(5)

    # 获取联系人
    raw = await cdp_core.js(conn, SCRAPE_INBOX_JS, timeout=15)
    if not raw:
        print("  ❌ 收件箱为空")
        return False

    data = json.loads(raw)
    first_contact = data[0].get("display_name", "")
    print(f"  将同步第一个对话: {first_contact}")

    # 2. 点击进入对话
    print(f"\n[Y2] 点击进入 '{first_contact}' 的对话...")
    doc_result = await cdp_core.cdp(conn, "Runtime.evaluate", {
        "expression": "document",
        "returnByValue": False,
    })
    object_id = doc_result.get("result", {}).get("objectId")

    result = await cdp_core.cdp(conn, "Runtime.callFunctionOn", {
        "objectId": object_id,
        "functionDeclaration": FIND_CONTACT_JS,
        "arguments": [{"value": first_contact}],
        "returnByValue": True,
    })

    try:
        click_data = json.loads(result.get("result", {}).get("value", "{}"))
    except (json.JSONDecodeError, TypeError):
        click_data = {}

    if not click_data.get("success"):
        print(f"  ❌ 点击失败: {click_data}")
        return False

    print(f"  ✅ 进入对话")
    await asyncio.sleep(3)

    # 3. 执行 THREAD_SCRAPE_JS 抓取消息
    print("\n[Y3] 执行 THREAD_SCRAPE_JS 抓取对话消息...")
    raw_msgs = await cdp_core.js(conn, THREAD_SCRAPE_JS, timeout=15)

    if not raw_msgs:
        print("  ⚠️ 消息抓取结果为空")
        shot = await cdp_core.screenshot(conn)
        print(f"  截图: {shot}")
        return False

    try:
        messages = json.loads(raw_msgs)
    except (json.JSONDecodeError, TypeError) as e:
        print(f"  ❌ JSON 解析失败: {e}")
        return False

    print(f"  抓取到 {len(messages)} 条消息:")
    for i, msg in enumerate(messages[:10], 1):
        sender = msg.get("sender", "?")
        content = msg.get("content", "")[:50]
        msg_type = msg.get("type", "text")
        print(f"    [{i}] ({sender}) [{msg_type}] {content}")

    if len(messages) > 10:
        print(f"    ... 还有 {len(messages) - 10} 条")

    shot = await cdp_core.screenshot(conn)
    print(f"  截图: {shot}")

    # 4. 测试 SCROLL_UP_JS 向上滚动
    print("\n[Y4] 执行 SCROLL_UP_JS 向上滚动加载历史...")
    scroll_result = await cdp_core.js(conn, SCROLL_UP_JS, timeout=5)
    print(f"  滚动结果: {scroll_result}")

    if scroll_result == "scrolled":
        await asyncio.sleep(2)
        raw_msgs2 = await cdp_core.js(conn, THREAD_SCRAPE_JS, timeout=15)
        if raw_msgs2:
            msgs2 = json.loads(raw_msgs2)
            print(f"  滚动后抓到 {len(msgs2)} 条消息（之前 {len(messages)} 条）")

            # 检查是否有新内容
            old_contents = {m.get("content", "")[:30] for m in messages}
            new_msgs = [m for m in msgs2 if m.get("content", "")[:30] not in old_contents]
            if new_msgs:
                print(f"  ✅ 新增 {len(new_msgs)} 条历史消息:")
                for m in new_msgs[:5]:
                    print(f"    ({m.get('sender', '?')}) {m.get('content', '')[:50]}")
            else:
                print(f"  消息数变化但内容相同（可能是视口变化）")
    elif scroll_result == "at_top":
        print("  已到顶部，无更多历史")
    else:
        print(f"  ⚠️ 滚动异常: {scroll_result}")

    return True


async def main():
    print("=" * 50)
    print("TikTok Sender + Syncer 测试")
    print("=" * 50)

    print("\n[0] 连接并导航到 TikTok messages...")
    try:
        conn = await safe_connect("https://www.tiktok.com/messages", wait=6)
    except Exception as e:
        print(f"  ❌ 连接失败: {e}")
        return

    try:
        # 测试 Sender
        sender_ok = await test_sender(conn)

        # 测试 Syncer
        syncer_ok = await test_syncer(conn)

        # 汇总
        print("\n" + "=" * 50)
        print("测试汇总")
        print("=" * 50)
        print(f"  Sender: {'✅ 通过' if sender_ok else '❌ 失败'}")
        print(f"  Syncer: {'✅ 通过' if syncer_ok else '❌ 失败'}")

    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
