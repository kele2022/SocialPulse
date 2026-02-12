#!/usr/bin/env python3
"""对话详情页深度消息抓取模块

职责:
- 导航到对话详情页（点击收件箱中的对话 或 直接 URL）
- 解析页面中的所有消息气泡
- 向上滚动加载历史消息
- 去重后批量写入 contacts_db
"""

import asyncio
import json
import logging
import random
import time
from datetime import datetime

import cdp_core
import contacts_db
from config import CONFIG

logger = logging.getLogger(__name__)

# 对话详情页消息抓取 JS
# 策略：找右侧对话滚动容器（按 x 坐标区分），定位消息子块区域，逐块解析
_THREAD_SCRAPE_JS = r"""
(function() {
    var messages = [];

    // 1. 找右侧对话滚动容器
    //    侧边栏 x < 400，对话区 x >= 400
    var allDivs = document.querySelectorAll('div');
    var container = null;
    for (var i = 0; i < allDivs.length; i++) {
        var d = allDivs[i];
        var style = window.getComputedStyle(d);
        if ((style.overflowY === 'auto' || style.overflowY === 'scroll') && d.scrollHeight > 100) {
            var rect = d.getBoundingClientRect();
            if (rect.left >= 400) {
                container = d;
                break;
            }
        }
    }
    if (!container) return JSON.stringify([]);

    // 2. 找消息子块区域
    //    container > wrapper，wrapper 中子元素最多的那个 = 消息列表
    var wrapper = container.children[0];
    if (!wrapper) return JSON.stringify([]);

    var msgArea = null;
    var maxChildren = 0;
    for (var i = 0; i < wrapper.children.length; i++) {
        var ch = wrapper.children[i];
        if (ch.children.length > maxChildren) {
            maxChildren = ch.children.length;
            msgArea = ch;
        }
    }
    // 如果 wrapper 本身就是消息列表（只有一层嵌套）
    if (!msgArea || maxChildren <= 1) {
        msgArea = wrapper;
    }

    // 3. 遍历消息块
    var containerRect = container.getBoundingClientRect();
    var containerMidX = containerRect.left + containerRect.width / 2;
    var currentTime = '';
    var dateRegex = /^(\d{4}年\d+月\d+日|\d{4}\/\d+\/\d+|今天|昨天|Yesterday|Today|周[一二三四五六日]|星期|เมื่อวาน|วัน)/;
    var skipTexts = ['查看个人主页', 'Instagram', '已读', '发消息'];

    for (var i = 0; i < msgArea.children.length; i++) {
        var block = msgArea.children[i];
        var blockText = block.textContent.trim();
        if (!blockText) continue;

        var blockRect = block.getBoundingClientRect();
        if (blockRect.height < 2) continue;

        // 跳过 profile header 和 UI 元素
        var isSkip = false;
        for (var s = 0; s < skipTexts.length; s++) {
            if (blockText === skipTexts[s]) { isSkip = true; break; }
        }
        if (isSkip) continue;
        if (blockText.includes('Instagram') && blockText.includes('查看个人主页')) continue;

        // 4. 提取日期分隔
        //    日期分隔块通常较短且匹配日期格式
        var innerSpans = block.querySelectorAll('span, div');
        var dateText = '';
        for (var j = 0; j < Math.min(8, innerSpans.length); j++) {
            var t = innerSpans[j].textContent.trim();
            // 只接受纯日期文本（没有其他消息混入）
            if (t && dateRegex.test(t) && t.length < 30
                && innerSpans[j].children.length === 0) {
                dateText = t;
                break;
            }
        }
        if (dateText) currentTime = dateText;

        // 5. 提取消息内容
        var msgContent = '';
        var hasMedia = false;

        // 优先找 div[dir="auto"]（纯文本消息）
        var dirAuto = block.querySelector('div[dir="auto"]');
        if (dirAuto) {
            msgContent = dirAuto.textContent.trim();
        }

        // 如果没有 dir=auto，找叶子 span 中的文本
        if (!msgContent) {
            var leafSpans = block.querySelectorAll('span');
            var parts = [];
            for (var k = 0; k < leafSpans.length; k++) {
                var sp = leafSpans[k];
                if (sp.children.length > 0) continue;  // 只取叶子
                if (sp.closest('button')) continue;
                var spText = sp.textContent.trim();
                // 排除日期文本
                if (spText && spText !== dateText && !dateRegex.test(spText)) {
                    parts.push(spText);
                }
            }
            if (parts.length > 0) {
                msgContent = parts.join(' ');
            }
        }

        // 媒体检测
        if (!msgContent) {
            if (block.querySelector('video')) {
                msgContent = '[视频]'; hasMedia = true;
            } else if (block.querySelector('audio')) {
                msgContent = '[语音]'; hasMedia = true;
            } else if (block.querySelector('img[src*="cdninstagram"], img[src*="scontent"]')) {
                msgContent = '[图片]'; hasMedia = true;
            }
        }

        if (!msgContent) continue;
        // 过滤掉纯日期块
        if (dateRegex.test(msgContent) && msgContent.length < 30) continue;
        // 过滤系统消息
        if (msgContent === '已读' || msgContent.indexOf('无法加载消息') === 0) continue;

        // 6. 发送者判断：头像 -> 对方；位置靠右 -> 自己
        var sender = 'me';
        var avatar = block.querySelector('img[draggable="false"][alt]');
        if (avatar) {
            sender = 'them';
        } else {
            // 找消息气泡的位置
            var bubble = dirAuto || block;
            var bubbleRect = bubble.getBoundingClientRect();
            var bubbleCenterX = bubbleRect.left + bubbleRect.width / 2;
            if (bubbleCenterX < containerMidX) {
                sender = 'them';
            }
        }

        messages.push({
            position: i,
            type: hasMedia ? 'media' : 'text',
            content: msgContent.substring(0, 500),
            sender: sender,
            time_raw: currentTime
        });
    }
    return JSON.stringify(messages);
})()
"""


async def parse_thread_messages(ws) -> list[dict]:
    """Parse visible messages from current conversation detail page."""
    raw = await cdp_core.js(ws, _THREAD_SCRAPE_JS, timeout=10)
    if not raw:
        return []
    try:
        messages = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        logger.warning("Failed to parse thread messages JSON")
        return []

    result = []
    for msg in messages:
        if msg.get("type") == "date_separator":
            continue
        if not msg.get("content"):
            continue
        result.append(msg)

    return result


async def get_thread_id_from_url(ws) -> str:
    """Extract thread_id from current page URL."""
    import re
    url = await cdp_core.js(ws, "window.location.pathname")
    if url and "/direct/t/" in url:
        m = re.search(r"/direct/t/(\d+)/", url)
        if m:
            return m.group(1)
    return ""


async def click_conversation(ws, display_name: str) -> bool:
    """Click a conversation in the inbox to enter its detail page.

    If the conversation is not visible, scrolls the inbox sidebar to find it.
    """
    import ig_monitor

    click_js = """
    (function(targetName) {
        var spans = document.querySelectorAll('span');
        for (var i = 0; i < spans.length; i++) {
            if (spans[i].textContent.trim() === targetName) {
                var el = spans[i].closest('[role="button"], [role="listitem"], [tabindex], a');
                if (el) { el.click(); return 'clicked'; }
            }
        }
        return 'not_found';
    })
    """
    # Try clicking directly first
    result = await cdp_core.js_with_args(ws, click_js, [{"value": display_name}], timeout=5)
    if result == "clicked":
        await asyncio.sleep(random.uniform(3, 5))
        return True

    # Not visible — scroll inbox to find it
    for _ in range(15):
        scroll_result = await ig_monitor.scroll_inbox_down(ws)
        if scroll_result != "scrolled":
            break
        await asyncio.sleep(1)
        result = await cdp_core.js_with_args(ws, click_js, [{"value": display_name}], timeout=5)
        if result == "clicked":
            await asyncio.sleep(random.uniform(3, 5))
            return True

    logger.warning(f"Could not click conversation: {display_name}")
    return False


async def go_back_to_inbox(ws) -> bool:
    """Navigate back to inbox from conversation detail."""
    await cdp_core.nav(ws, "https://www.instagram.com/direct/inbox/", 5)
    return True


async def scroll_up(ws) -> bool:
    """Scroll up in conversation to load older messages.

    Instagram uses flex-direction: column-reverse, so scrollTop=0
    is the bottom (newest). Negative scrollTop loads older messages.
    """
    scroll_js = """
    (function() {
        var allDivs = document.querySelectorAll('div');
        var container = null;
        for (var i = 0; i < allDivs.length; i++) {
            var d = allDivs[i];
            var style = window.getComputedStyle(d);
            if ((style.overflowY === 'auto' || style.overflowY === 'scroll') && d.scrollHeight > 100) {
                var rect = d.getBoundingClientRect();
                if (rect.left >= 400) { container = d; break; }
            }
        }
        if (!container) return 'no_container';

        var oldScrollTop = container.scrollTop;
        var minScroll = -(container.scrollHeight - container.clientHeight);
        container.scrollBy(0, -500);
        if (container.scrollTop < minScroll) container.scrollTop = minScroll;
        return container.scrollTop < oldScrollTop ? 'scrolled' : 'at_top';
    })()
    """
    result = await cdp_core.js(ws, scroll_js, timeout=5)
    return result == "scrolled"


async def sync_conversation(
    ws,
    display_name: str,
    thread_id: str = "",
    max_scrolls: int = None,
    max_messages: int = 200,
    timeout: int = None,
) -> dict:
    """Sync a single conversation: enter detail page, scrape messages, scroll for more."""
    if max_scrolls is None:
        max_scrolls = CONFIG["deep_sync_max_scrolls"]
    if timeout is None:
        timeout = CONFIG["deep_sync_timeout"]

    result = {
        "success": False, "new_messages": 0, "total_scraped": 0,
        "found_breakpoint": False, "thread_id": thread_id, "error": None,
    }

    all_collected = []
    collected_fps = set()

    try:
        if not await click_conversation(ws, display_name):
            result["error"] = f"Could not click conversation: {display_name}"
            return result

        if not thread_id:
            thread_id = await get_thread_id_from_url(ws)
            result["thread_id"] = thread_id

        known_fps = contacts_db.get_known_fingerprints(display_name)

        scroll_count = 0
        no_change_count = 0
        start_time = time.time()
        found_breakpoint = False

        while True:
            elapsed = time.time() - start_time
            if elapsed > timeout:
                logger.info(f"Sync timeout ({elapsed:.0f}s) for {display_name}")
                break
            if scroll_count > max_scrolls:
                logger.info(f"Max scrolls ({scroll_count}) for {display_name}")
                break
            if len(all_collected) >= max_messages:
                logger.info(f"Max messages ({len(all_collected)}) for {display_name}")
                break

            visible = await parse_thread_messages(ws)
            new_in_batch = 0

            for msg in visible:
                ts = msg.get("time_raw", "") or datetime.now().isoformat()
                fp = contacts_db.message_fingerprint(
                    msg["sender"], msg["content"], ts
                )

                if fp in known_fps:
                    found_breakpoint = True
                    break

                if fp not in collected_fps:
                    msg["fingerprint"] = fp
                    msg["timestamp"] = ts
                    all_collected.append(msg)
                    collected_fps.add(fp)
                    new_in_batch += 1

            if found_breakpoint:
                logger.info(f"Found breakpoint for {display_name} after {len(all_collected)} msgs")
                break

            if new_in_batch == 0:
                no_change_count += 1
                if no_change_count >= 3:
                    logger.info(f"No new messages after {no_change_count} scrolls for {display_name}")
                    break
            else:
                no_change_count = 0

            could_scroll = await scroll_up(ws)
            if not could_scroll:
                logger.info(f"Reached top of conversation for {display_name}")
                break
            scroll_count += 1

            wait = random.uniform(
                CONFIG["deep_sync_scroll_wait_min"],
                CONFIG["deep_sync_scroll_wait_max"],
            )
            await asyncio.sleep(wait)

        all_collected.reverse()
        stored_count = 0
        for msg in all_collected:
            stored = contacts_db.add_message(
                display_name,
                msg["sender"],
                msg["content"],
                msg_type=msg.get("type", "text"),
                timestamp=msg.get("timestamp"),
                sync_source="thread_scrape",
            )
            if stored:
                stored_count += 1

        result["success"] = True
        result["new_messages"] = stored_count
        result["total_scraped"] = len(all_collected)
        result["found_breakpoint"] = found_breakpoint
        logger.info(
            f"Synced {display_name}: {stored_count} new / {len(all_collected)} scraped "
            f"(breakpoint={'yes' if found_breakpoint else 'no'})"
        )

    except Exception as e:
        result["error"] = str(e)
        logger.exception(f"Error syncing {display_name}: {e}")
        if all_collected:
            all_collected.reverse()
            for msg in all_collected:
                contacts_db.add_message(
                    display_name, msg["sender"], msg["content"],
                    msg_type=msg.get("type", "text"),
                    timestamp=msg.get("timestamp"),
                    sync_source="thread_scrape",
                )
    finally:
        await go_back_to_inbox(ws)

    return result


# --- Sync State Management ---

_SYNC_STATE_PATH = CONFIG["sync_state_path"]


def load_sync_state() -> dict:
    """Load sync state from file."""
    import os
    if not os.path.exists(_SYNC_STATE_PATH):
        return {"last_global_sync": "", "conversations": {}}
    try:
        with open(_SYNC_STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError):
        return {"last_global_sync": "", "conversations": {}}


def save_sync_state(state: dict):
    """Save sync state atomically."""
    import os
    tmp = _SYNC_STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.rename(tmp, _SYNC_STATE_PATH)


def determine_run_mode() -> str:
    """Determine sync mode based on last sync time.

    Returns: "first_run" | "normal" | "recovery_light" | "recovery_deep"
    """
    state = load_sync_state()
    last_sync = state.get("last_global_sync", "")

    if not last_sync:
        return "first_run"

    try:
        last_time = datetime.fromisoformat(last_sync)
    except (ValueError, TypeError):
        return "first_run"

    gap_hours = (datetime.now() - last_time).total_seconds() / 3600

    if gap_hours < 0.5:
        return "normal"
    elif gap_hours < 24:
        return "recovery_light"
    else:
        return "recovery_deep"


async def first_run_sync(ws, tg_app=None) -> dict:
    """First run: bulk sync top N conversations."""
    import ig_monitor

    max_convs = CONFIG["first_run_max_conversations"]
    max_msgs = CONFIG["first_run_max_messages"]
    max_scrolls = CONFIG["first_run_max_scrolls"]
    batch_size = CONFIG["first_run_batch_size"]

    logger.info(f"=== First Run Sync: up to {max_convs} conversations, {max_msgs} msgs each ===")

    if tg_app:
        await tg_app.bot.send_message(
            CONFIG["tg_chat_id"],
            f"🔄 首次同步开始\n正在抓取最近 {max_convs} 个对话的历史消息...\n预计耗时 15-20 分钟",
        )

    inbox_max_scrolls = CONFIG.get("first_run_inbox_max_scrolls", 15)
    conversations = await ig_monitor.scrape_inbox_full(ws, max_scrolls=inbox_max_scrolls)
    if not conversations:
        logger.warning("No conversations found in inbox")
        return {"synced": 0, "total_messages": 0}

    to_sync = conversations[:max_convs]
    total_synced = 0
    total_messages = 0

    for i, conv in enumerate(to_sync):
        name = conv.get("display_name", "?")
        thread_id = conv.get("thread_id", "")

        logger.info(f"First run sync [{i+1}/{len(to_sync)}]: {name}")

        result = await sync_conversation(
            ws, name,
            thread_id=thread_id,
            max_scrolls=max_scrolls,
            max_messages=max_msgs,
            timeout=CONFIG["deep_sync_timeout"],
        )

        if result["success"]:
            total_synced += 1
            total_messages += result["new_messages"]

        if tg_app and (i + 1) % batch_size == 0:
            await tg_app.bot.send_message(
                CONFIG["tg_chat_id"],
                f"⏳ 同步进度: {i+1}/{len(to_sync)} 个对话完成",
            )

        if i < len(to_sync) - 1:
            delay = random.uniform(
                CONFIG["deep_sync_between_chats_min"],
                CONFIG["deep_sync_between_chats_max"],
            )
            if (i + 1) % batch_size == 0:
                delay = random.uniform(
                    CONFIG["first_run_batch_pause_min"],
                    CONFIG["first_run_batch_pause_max"],
                )
                logger.info(f"Batch pause: {delay:.0f}s")
            await asyncio.sleep(delay)

    state = load_sync_state()
    state["last_global_sync"] = datetime.now().isoformat()
    save_sync_state(state)

    logger.info(f"First run sync complete: {total_synced}/{len(to_sync)} conversations, {total_messages} messages")

    if tg_app:
        await tg_app.bot.send_message(
            CONFIG["tg_chat_id"],
            f"✅ 首次同步完成\n联系人: {total_synced} 个\n消息总数: {total_messages} 条",
        )

    return {"synced": total_synced, "total_messages": total_messages}


async def recovery_sync(ws, tg_app=None, mode="recovery_light") -> dict:
    """Recovery after downtime: sync conversations with changes."""
    import ig_monitor

    max_scrolls = (
        CONFIG["recovery_max_scrolls_light"]
        if mode == "recovery_light"
        else CONFIG["recovery_max_scrolls_deep"]
    )
    total_timeout = CONFIG["recovery_timeout"]

    state = load_sync_state()
    last_sync = state.get("last_global_sync", "unknown")
    logger.info(f"=== Recovery Sync ({mode}): last sync at {last_sync} ===")

    if tg_app:
        await tg_app.bot.send_message(
            CONFIG["tg_chat_id"],
            f"🔄 停机恢复同步中...\n上次同步: {last_sync}",
        )

    conversations = await ig_monitor.scrape_inbox_full(ws, max_scrolls=10)
    if not conversations:
        return {"synced": 0, "total_messages": 0}

    last_state = await ig_monitor.load_last_state()
    old_convs = last_state.get("conversations", {})

    changed = []
    for conv in conversations:
        name = conv.get("display_name", "")
        old = old_convs.get(name, {})
        if (conv.get("last_message") != old.get("last_message", "")
                and conv.get("snippet_sender") == "them"):
            changed.append(conv)

    if mode == "recovery_deep":
        top_names = {c.get("display_name") for c in changed}
        for conv in conversations[:10]:
            if conv.get("display_name") not in top_names:
                changed.append(conv)

    total_synced = 0
    total_messages = 0
    start = time.time()

    for i, conv in enumerate(changed):
        if time.time() - start > total_timeout:
            logger.warning(f"Recovery timeout after {i} conversations")
            break

        name = conv.get("display_name", "?")
        thread_id = conv.get("thread_id", "")

        result = await sync_conversation(
            ws, name,
            thread_id=thread_id,
            max_scrolls=max_scrolls,
        )

        if result["success"]:
            total_synced += 1
            total_messages += result["new_messages"]

        if i < len(changed) - 1:
            await asyncio.sleep(random.uniform(
                CONFIG["deep_sync_between_chats_min"],
                CONFIG["deep_sync_between_chats_max"],
            ))

    state["last_global_sync"] = datetime.now().isoformat()
    save_sync_state(state)

    logger.info(f"Recovery sync complete: {total_synced} conversations, {total_messages} messages")

    if tg_app:
        await tg_app.bot.send_message(
            CONFIG["tg_chat_id"],
            f"✅ 恢复同步完成\n检查对话: {len(changed)} 个\n新消息: {total_messages} 条",
        )

    return {"synced": total_synced, "total_messages": total_messages}
