"""impl/platforms/fb/sender.py -- FBSender: Facebook Messenger 消息发送器。"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import cdp_core
from impl.cdp_base import CDPBasedSender

logger = logging.getLogger(__name__)


class FBSender(CDPBasedSender):
    """Facebook Messenger 消息发送器，继承 CDPBasedSender 模板方法。"""

    @property
    def platform_id(self) -> str:
        return "messenger"

    @property
    def inbox_url(self) -> str:
        return "https://www.messenger.com/"

    async def _find_and_click_contact(self, conn: Any, name: str) -> dict:
        """在 Messenger 侧边栏中找到并点击联系人。"""
        doc_result = await cdp_core.cdp(conn, "Runtime.evaluate", {
            "expression": "document",
            "returnByValue": False,
        })
        object_id = doc_result.get("result", {}).get("objectId")
        if not object_id:
            return {"success": False, "error": "Cannot get document objectId"}

        result = await cdp_core.cdp(conn, "Runtime.callFunctionOn", {
            "objectId": object_id,
            "functionDeclaration": """function(targetName) {
                // 精确匹配
                for (const span of document.querySelectorAll('span')) {
                    const text = span.textContent.trim();
                    if (text === targetName) {
                        const el = span.closest('a, [role="row"], [role="listitem"], [role="button"], [tabindex]');
                        if (el) { el.click(); return JSON.stringify({success: true, matched: text}); }
                    }
                }
                // 模糊匹配
                for (const span of document.querySelectorAll('span')) {
                    const text = span.textContent.trim();
                    if ((text.includes(targetName) || targetName.includes(text)) && text.length > 1) {
                        const el = span.closest('a, [role="row"], [role="listitem"], [role="button"], [tabindex]');
                        if (el) { el.click(); return JSON.stringify({success: true, matched: text, partial: true}); }
                    }
                }
                // 收集可用名称
                let names = [];
                for (const item of document.querySelectorAll('[role="row"], [role="listitem"]')) {
                    const n = item.querySelector('span')?.textContent?.trim();
                    if (n && n.length > 0 && n.length < 50) names.push(n);
                }
                return JSON.stringify({success: false, available: names.slice(0, 15)});
            }""",
            "arguments": [{"value": name}],
            "returnByValue": True,
        })

        try:
            return json.loads(result.get("result", {}).get("value", "{}"))
        except (json.JSONDecodeError, TypeError):
            return {"success": False, "error": "Parse failed"}

    async def _send_message_in_thread(self, conn: Any, message: str) -> dict:
        """在 Messenger 当前对话中发送消息。"""
        # Messenger 的输入框结构与 IG 类似
        focused = await cdp_core.js(conn, """
        (function() {
            let input = document.querySelector('[role="textbox"][contenteditable="true"]');
            if (input) { input.focus(); return 'textbox'; }
            input = document.querySelector('div[contenteditable="true"]');
            if (input) { input.focus(); return 'contenteditable'; }
            input = document.querySelector('textarea');
            if (input) { input.focus(); return 'textarea'; }
            return '';
        })()
        """)

        if not focused:
            return {"success": False, "error": "Message input not found"}

        await asyncio.sleep(0.3)
        await cdp_core.cdp(conn, "Input.insertText", {"text": message})
        await asyncio.sleep(0.5)

        for event_type in ["keyDown", "keyUp"]:
            await cdp_core.cdp(conn, "Input.dispatchKeyEvent", {
                "type": event_type,
                "key": "Enter",
                "code": "Enter",
                "windowsVirtualKeyCode": 13,
                "nativeVirtualKeyCode": 13,
            })

        return {"success": True}
