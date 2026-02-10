#!/usr/bin/env python3
"""消息发送模块 - 通过 CDP 操控 Chrome 发送 Instagram 私信"""

import asyncio
import json
import logging

from config import CONFIG
import cdp_core
import contacts_db

logger = logging.getLogger(__name__)


async def find_and_click_contact(ws, name):
    """在收件箱中找到并点击联系人

    使用 Runtime.callFunctionOn 安全传参，避免 JS 注入。

    返回: {"success": True/False, "matched": "...", "available": [...]}
    """
    # 获取 document 的 objectId
    doc_result = await cdp_core.cdp(ws, "Runtime.evaluate", {
        "expression": "document",
        "returnByValue": False
    })
    object_id = doc_result.get("result", {}).get("objectId")
    if not object_id:
        return {"success": False, "error": "Cannot get document objectId"}

    # 通过 callFunctionOn 安全传参
    result = await cdp_core.cdp(ws, "Runtime.callFunctionOn", {
        "objectId": object_id,
        "functionDeclaration": """function(targetName) {
            // 精确匹配
            for (const span of document.querySelectorAll('span')) {
                const text = span.textContent.trim();
                if (text === targetName) {
                    const el = span.closest('a, [role="button"], [role="listitem"], [tabindex]');
                    if (el) { el.click(); return JSON.stringify({success: true, matched: text}); }
                    let p = span;
                    for (let i = 0; i < 15; i++) {
                        p = p.parentElement;
                        if (!p) break;
                        if (p.tagName === 'A' || p.getAttribute('role') === 'button' || p.tabIndex >= 0) {
                            p.click(); return JSON.stringify({success: true, matched: text});
                        }
                    }
                }
            }
            // 模糊匹配
            for (const span of document.querySelectorAll('span')) {
                const text = span.textContent.trim();
                if ((text.includes(targetName) || targetName.includes(text)) && text.length > 1) {
                    const el = span.closest('a, [role="button"], [role="listitem"], [tabindex]');
                    if (el) { el.click(); return JSON.stringify({success: true, matched: text, partial: true}); }
                }
            }
            // 收集可用名称
            let names = [];
            for (const item of document.querySelectorAll('[role="listitem"], [role="option"]')) {
                const n = item.querySelector('span')?.textContent?.trim();
                if (n && n.length > 0 && n.length < 50) names.push(n);
            }
            return JSON.stringify({success: false, available: names.slice(0, 15)});
        }""",
        "arguments": [{"value": name}],
        "returnByValue": True
    })

    try:
        return json.loads(result.get("result", {}).get("value", "{}"))
    except (json.JSONDecodeError, TypeError):
        return {"success": False, "error": "Parse failed"}


async def send_message(ws, message):
    """发送消息到当前打开的对话

    流程：聚焦输入框 -> insertText -> Enter
    """
    # 聚焦输入框
    focused = await cdp_core.js(ws, """
    (function() {
        let input = document.querySelector('[role="textbox"][contenteditable="true"]');
        if (input) { input.focus(); return 'textbox'; }
        input = document.querySelector('textarea[placeholder]');
        if (input) { input.focus(); return 'textarea'; }
        input = document.querySelector('[contenteditable="true"]');
        if (input) { input.focus(); return 'contenteditable'; }
        return '';
    })()
    """)

    if not focused:
        return {"success": False, "error": "Message input not found"}

    await asyncio.sleep(0.3)

    # 输入文本
    await cdp_core.cdp(ws, "Input.insertText", {"text": message})
    await asyncio.sleep(0.5)

    # 按回车发送
    for event_type in ["keyDown", "keyUp"]:
        await cdp_core.cdp(ws, "Input.dispatchKeyEvent", {
            "type": event_type,
            "key": "Enter",
            "code": "Enter",
            "windowsVirtualKeyCode": 13,
            "nativeVirtualKeyCode": 13
        })

    return {"success": True}


async def reply_to(contact_name, message):
    """完整回复流程：连接 -> 导航 -> 找联系人 -> 发送 -> 记录

    返回: {"success": True/False, "error": "...", "screenshot": "..."}
    """
    await cdp_core.acquire_lock()
    try:
        async with await cdp_core.connect() as ws:
            # 导航到收件箱
            await cdp_core.nav(ws, "https://www.instagram.com/direct/inbox/", 4)
            await cdp_core.dismiss_popups(ws)

            # 找到并点击联系人
            click = await find_and_click_contact(ws, contact_name)
            if not click.get("success"):
                shot = await cdp_core.screenshot(ws)
                result = {
                    "success": False,
                    "error": f"Contact '{contact_name}' not found",
                    "screenshot": shot
                }
                if "available" in click:
                    result["available_contacts"] = click["available"]
                return result

            await asyncio.sleep(3)

            # 发送消息
            send_result = await send_message(ws, message)
            if not send_result.get("success"):
                shot = await cdp_core.screenshot(ws)
                return {
                    "success": False,
                    "error": send_result.get("error"),
                    "screenshot": shot
                }

            await asyncio.sleep(2)

            # 记录到联系人数据库
            contacts_db.add_message(contact_name, "me", message)

            shot = await cdp_core.screenshot(ws)
            return {
                "success": True,
                "contact": contact_name,
                "message": message,
                "screenshot": shot
            }

    except Exception as e:
        logger.error(f"回复失败: {e}")
        return {"success": False, "error": str(e)}

    finally:
        cdp_core.release_lock()
