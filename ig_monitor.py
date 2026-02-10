#!/usr/bin/env python3
"""收件箱监控模块 - 抓取 Instagram 收件箱并检测新消息"""

import asyncio
import json
import os
import logging
from datetime import datetime

from config import CONFIG
import cdp_core
import contacts_db

logger = logging.getLogger(__name__)

# 收件箱抓取 JS 脚本
_SCRAPE_JS = """
(function() {
    let results = [];
    // 通过 <a href="/direct/t/"> 锚点定位对话
    let links = document.querySelectorAll('a[href*="/direct/t/"]');
    for (let link of links) {
        let row = link.closest('[role="listitem"]') || link.parentElement;
        let spans = row.querySelectorAll('span');
        let data = {thread_url: link.getAttribute('href')};

        // 提取所有 span 文本
        let texts = [];
        for (let s of spans) {
            let t = s.textContent.trim();
            if (t && t.length > 0) texts.push(t);
        }

        // 时间正则（多语言：中文/英文/泰文）
        let timeRegex = /^(\\d+\\s*(天|周|小时|分钟|秒|[dhmsw]|ชั่วโมง|นาที|วัน|สัปดาห์)|在线|刚刚|昨天|Active|Just now|Yesterday|เมื่อวาน)/;

        // 从后向前找时间
        for (let i = texts.length - 1; i >= 0; i--) {
            if (timeRegex.test(texts[i])) {
                data.relative_time = texts[i];
                texts.splice(i, 1);
                break;
            }
        }

        // 第一个非空文本 = 名字（过滤掉已知 UI 文本）
        if (texts.length > 0) data.display_name = texts[0];

        // 最后一个文本 = 消息预览
        if (texts.length > 1) {
            let msg = texts[texts.length - 1];
            // 多语言 "你：" 前缀检测
            let mePrefix = /^(你：|You:|คุณ:|You sent |你发送了)/;
            if (mePrefix.test(msg)) {
                data.snippet_sender = "me";
                data.last_message = msg.replace(mePrefix, "").trim();
            } else {
                data.snippet_sender = "them";
                data.last_message = msg;
            }
        }

        if (data.display_name && data.thread_url) results.push(data);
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
            await cdp_core.nav(ws, "https://www.instagram.com/direct/inbox/", 5)
            await cdp_core.dismiss_popups(ws)
            await asyncio.sleep(2)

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
                    msg["last_message"]
                )

        finally:
            await ws.close()

    except Exception as e:
        logger.error(f"检查流程异常: {e}")
        result["error"] = str(e)

    finally:
        cdp_core.release_lock()

    return result
