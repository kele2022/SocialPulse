"""impl/platforms/tiktok/sender.py -- TKSender: TikTok 消息发送器。"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import cdp_core
from impl.cdp_base import CDPBasedSender
from impl.platforms.tiktok.scripts import (
    CLICK_MESSAGE_BUTTON_JS, FIND_CONTACT_JS, FOCUS_INPUT_JS,
)

logger = logging.getLogger(__name__)


class TKSender(CDPBasedSender):
    """TikTok 消息发送器，继承 CDPBasedSender 模板方法。"""

    @property
    def platform_id(self) -> str:
        return "tiktok"

    @property
    def inbox_url(self) -> str:
        return "https://www.tiktok.com/messages"

    async def _find_and_click_contact(self, conn: Any, name: str) -> dict:
        """在 TikTok 对话列表中找到并点击联系人。"""
        doc_result = await cdp_core.cdp(conn, "Runtime.evaluate", {
            "expression": "document",
            "returnByValue": False,
        })
        object_id = doc_result.get("result", {}).get("objectId")
        if not object_id:
            return {"success": False, "error": "Cannot get document objectId"}

        result = await cdp_core.cdp(conn, "Runtime.callFunctionOn", {
            "objectId": object_id,
            "functionDeclaration": FIND_CONTACT_JS,
            "arguments": [{"value": name}],
            "returnByValue": True,
        })

        try:
            return json.loads(result.get("result", {}).get("value", "{}"))
        except (json.JSONDecodeError, TypeError):
            return {"success": False, "error": "Parse failed"}

    async def _send_message_in_thread(self, conn: Any, message: str) -> dict:
        """在当前 TikTok 对话中发送消息。"""
        focused = await cdp_core.js(conn, FOCUS_INPUT_JS)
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

        # 检查发送后是否有错误提示
        await asyncio.sleep(1.0)
        warning = await cdp_core.js(conn, """
        (function() {
            var w = document.querySelector('[data-e2e="dm-warning"]');
            return w ? w.textContent.trim() : '';
        })()
        """)
        if warning:
            logger.warning(f"TikTok DM warning: {warning}")
            return {"success": False, "error": f"DM warning: {warning}"}

        return {"success": True}

    async def _send_via_fallback(self, conn: Any, contact_name: str, message: str) -> dict | None:
        """通过用户主页发送消息（备用方案）。"""
        profile_url = f"https://www.tiktok.com/@{contact_name}"
        await cdp_core.nav(conn, profile_url, 5)
        await cdp_core.dismiss_popups(conn)

        click = await cdp_core.js(conn, CLICK_MESSAGE_BUTTON_JS)
        if click != "clicked":
            return {"success": False, "error": f"Profile '@{contact_name}' has no message button"}

        await asyncio.sleep(4)
        return await self._send_message_in_thread(conn, message)
