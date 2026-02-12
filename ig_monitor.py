#!/usr/bin/env python3
"""收件箱监控模块 - 抓取 Instagram 收件箱并检测新消息"""

import asyncio
import json
import os
import logging
import random
from datetime import datetime

from config import CONFIG
import cdp_core
import contacts_db

logger = logging.getLogger(__name__)

# 收件箱抓取 JS 脚本
_SCRAPE_JS = """
(function() {
    let results = [];
    // IG 当前 DOM：对话行是 div[role="button"] 且包含 img（头像）
    let buttons = document.querySelectorAll('div[role="button"]');
    // 时间正则（多语言：中文/英文/泰文）
    let timeRegex = /^(\\d+\\s*(天|周|小时|分钟|秒|[dhmsw]|ชั่วโมง|นาที|วัน|สัปดาห์)|在线|刚刚|昨天|Active|Just now|Yesterday|เมื่อวาน|\\d+\\s*分钟前在线)/;
    let mePrefix = /^(你[：:]\\s*|You:\\s*|คุณ:\\s*|You sent |你发送了)/;

    for (let btn of buttons) {
        if (!btn.querySelector('img')) continue;
        let text = btn.innerText.trim();
        // 对话行必须包含 "·" 分隔符（消息行）或在线状态
        let isConversation = text.includes('·') || /\\d+\\s*分钟前在线/.test(text);
        if (!isConversation) continue;

        // 按换行分割，去除空白行和 "·"
        let lines = text.split('\\n').map(l => l.trim()).filter(l => l.length > 0 && l !== '·' && l !== '\\u00a0');
        if (lines.length < 1) continue;

        let data = {};
        data.display_name = lines[0];

        // 从后向前找时间
        for (let i = lines.length - 1; i >= 1; i--) {
            if (timeRegex.test(lines[i])) {
                data.relative_time = lines[i];
                lines.splice(i, 1);
                break;
            }
        }

        // 第二行（如果有）= 消息预览
        if (lines.length > 1) {
            let msg = lines[1];
            if (mePrefix.test(msg)) {
                data.snippet_sender = 'me';
                data.last_message = msg.replace(mePrefix, '').trim();
            } else {
                data.snippet_sender = 'them';
                data.last_message = msg;
            }
        } else {
            // 只有名字没有消息（如仅显示在线状态）
            data.snippet_sender = '';
            data.last_message = '';
        }

        // 无 thread_url（IG 当前 DOM 不包含链接），用 display_name 作为标识
        data.thread_url = data.display_name;

        // 尝试从 DOM 提取 thread_id
        data.thread_id = '';
        var parent = btn;
        for (var p = 0; p < 15; p++) {
            if (!parent) break;
            var link = parent.querySelector('a[href*="/direct/t/"]');
            if (link) {
                var m = link.href.match(/\\/direct\\/t\\/(\\d+)\\//);
                if (m) { data.thread_id = m[1]; break; }
            }
            parent = parent.parentElement;
        }

        if (data.display_name) results.push(data);
    }

    return JSON.stringify(results);
})()
"""


async def scrape_inbox(ws):
    """结构化抓取 IG 收件箱

    返回对话列表，每项包含:
    - display_name: 联系人显示名
    - last_message: 最后一条消息预览
    - snippet_sender: "me" 或 "them"
    - relative_time: 相对时间
    - thread_url: 对话链接
    """
    try:
        raw = await cdp_core.js(ws, _SCRAPE_JS, timeout=15)
        if not raw:
            logger.warning("收件箱抓取返回空结果")
            return []

        conversations = json.loads(raw)
        if not isinstance(conversations, list):
            logger.warning(f"收件箱抓取结果格式异常: {type(conversations)}")
            return []

        logger.info(f"抓取到 {len(conversations)} 个对话")
        return conversations

    except json.JSONDecodeError as e:
        logger.error(f"收件箱 JSON 解析失败: {e}")
        return []
    except Exception as e:
        logger.error(f"收件箱抓取异常: {e}")
        # 回退：截图告警
        try:
            shot = await cdp_core.screenshot(ws)
            logger.error(f"已截图保存: {shot}")
        except Exception:
            pass
        return []


_SCROLL_INBOX_JS = """
(function() {
    var allDivs = document.querySelectorAll('div');
    var container = null;
    for (var i = 0; i < allDivs.length; i++) {
        var d = allDivs[i];
        var style = window.getComputedStyle(d);
        if ((style.overflowY === 'auto' || style.overflowY === 'scroll') && d.scrollHeight > 100) {
            var rect = d.getBoundingClientRect();
            if (rect.left < 400 && rect.width > 50 && rect.width < 500) {
                container = d;
                break;
            }
        }
    }
    if (!container) return 'no_container';

    var oldScrollTop = container.scrollTop;
    var maxScroll = container.scrollHeight - container.clientHeight;
    container.scrollTop = Math.min(maxScroll, container.scrollTop + 600);
    return container.scrollTop > oldScrollTop ? 'scrolled' : 'at_bottom';
})()
"""


async def scroll_inbox_down(ws) -> str:
    """Scroll inbox sidebar down to load more conversations.

    Returns: 'scrolled' | 'at_bottom' | 'no_container'
    """
    try:
        result = await cdp_core.js(ws, _SCROLL_INBOX_JS, timeout=5)
        return result or "no_container"
    except Exception as e:
        logger.warning(f"收件箱滚动失败: {e}")
        return "error"


async def scrape_inbox_full(ws, max_scrolls=15) -> list:
    """带滚动的收件箱抓取，加载所有可见对话。

    循环: 抓取 → 去重合并 → 滚动 → 等待加载 → 重复
    直到连续 2 次无新对话或到达底部。
    """
    all_conversations = []
    seen_names = set()
    no_new_count = 0

    for scroll_num in range(max_scrolls + 1):
        batch = await scrape_inbox(ws)
        new_count = 0

        for conv in batch:
            name = conv.get("display_name", "")
            if name and name not in seen_names:
                all_conversations.append(conv)
                seen_names.add(name)
                new_count += 1

        if scroll_num == 0:
            logger.info(f"收件箱初始可见: {len(all_conversations)} 个对话")

        if new_count == 0:
            no_new_count += 1
            if no_new_count >= 2:
                logger.info(f"收件箱滚动结束: 连续 {no_new_count} 次无新对话")
                break
        else:
            no_new_count = 0

        if scroll_num >= max_scrolls:
            break

        result = await scroll_inbox_down(ws)
        if result != "scrolled":
            logger.info(f"收件箱已到底部 ({result})")
            break

        await asyncio.sleep(random.uniform(1.5, 2.5))

    logger.info(f"收件箱滚动完成: 共 {len(all_conversations)} 个对话 (滚动 {scroll_num} 次)")
    return all_conversations


async def load_last_state():
    """读取 last_state.json"""
    state_path = CONFIG["last_state_path"]
    if not os.path.exists(state_path):
        return {"conversations": {}, "checked_at": ""}
    try:
        with open(state_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError) as e:
        logger.warning(f"读取 last_state.json 失败: {e}")
        return {"conversations": {}, "checked_at": ""}


async def save_state(conversations):
    """保存当前状态到 last_state.json（原子写入）"""
    state_path = CONFIG["last_state_path"]
    now = datetime.now().isoformat()

    state = {
        "conversations": {},
        "checked_at": now
    }

    for conv in conversations:
        thread_url = conv.get("thread_url", "")
        if thread_url:
            state["conversations"][thread_url] = {
                "display_name": conv.get("display_name", ""),
                "last_message": conv.get("last_message", ""),
                "snippet_sender": conv.get("snippet_sender", ""),
                "relative_time": conv.get("relative_time", ""),
                "seen_at": now
            }

    # 原子写入
    tmp_path = state_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.rename(tmp_path, state_path)

    logger.debug(f"状态已保存: {len(state['conversations'])} 个对话")


async def detect_new_messages(current, last_state):
    """对比检测新消息

    使用 thread_url 作为主键。

    返回新消息列表:
    [{"display_name": "...", "last_message": "...", "thread_url": "...", "type": "new_conversation|new_message"}]
    """
    new_messages = []
    old_convs = last_state.get("conversations", {})

    for conv in current:
        thread_url = conv.get("thread_url", "")
        if not thread_url:
            continue

        display_name = conv.get("display_name", "unknown")
        last_message = conv.get("last_message", "")
        snippet_sender = conv.get("snippet_sender", "")

        if thread_url not in old_convs:
            # 新对话
            if snippet_sender == "them":
                new_messages.append({
                    "display_name": display_name,
                    "last_message": last_message,
                    "thread_url": thread_url,
                    "type": "new_conversation"
                })
                logger.info(f"新对话: {display_name} - {last_message[:30]}")
        else:
            old = old_convs[thread_url]
            if last_message != old.get("last_message", ""):
                # 消息有变化
                if snippet_sender == "them":
                    # 对方发的新消息
                    new_messages.append({
                        "display_name": display_name,
                        "last_message": last_message,
                        "thread_url": thread_url,
                        "type": "new_message"
                    })
                    logger.info(f"新消息: {display_name} - {last_message[:30]}")
                # snippet_sender == "me" 的跳过（自己发的）

    return new_messages


async def check_for_new():
    """完整检查流程：连接 -> 登录检查 -> 导航 -> 抓取 -> 对比 -> 保存

    返回:
    {
        "new_messages": [...],
        "login_ok": True/False,
        "error": None/str
    }
    """
    result = {
        "new_messages": [],
        "login_ok": False,
        "error": None
    }

    await cdp_core.acquire_lock()
    try:
        # 确保 Chrome 运行
        chrome_ok = await cdp_core.ensure_chrome()
        if not chrome_ok:
            result["error"] = "Chrome 未运行且启动失败"
            return result

        # 连接
        ws = await cdp_core.connect()
        try:
            # 导航到收件箱
            await cdp_core.nav(ws, "https://www.instagram.com/direct/inbox/", 7)
            await cdp_core.dismiss_popups(ws)
            await asyncio.sleep(3)

            # 检查登录状态
            login_ok = await cdp_core.check_login(ws)
            result["login_ok"] = login_ok
            if not login_ok:
                shot = await cdp_core.screenshot(ws)
                result["error"] = f"未登录 Instagram（截图: {shot}）"
                return result

            # 抓取收件箱
            conversations = await scrape_inbox(ws)

            if not conversations:
                # 空结果可能是页面未加载完成，截图保存
                logger.warning("收件箱为空，可能页面未加载完成")
                shot = await cdp_core.screenshot(ws)
                result["error"] = f"收件箱抓取为空（截图: {shot}）"
                return result

            # 加载上次状态
            last_state = await load_last_state()

            # 对比检测
            new_messages = await detect_new_messages(conversations, last_state)
            result["new_messages"] = new_messages

            # 保存当前状态
            await save_state(conversations)

            # 将新消息记录到联系人数据库
            for msg in new_messages:
                contacts_db.add_message(
                    msg["display_name"],
                    msg["display_name"],  # sender = 对方
                    msg["last_message"],
                    sync_source="inbox_preview",
                )

        finally:
            await ws.close()

    except Exception as e:
        logger.error(f"检查流程异常: {e}")
        result["error"] = str(e)

    finally:
        cdp_core.release_lock()

    return result
