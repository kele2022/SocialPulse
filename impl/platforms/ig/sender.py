"""impl/platforms/ig/sender.py -- IGSender: IG 消息发送器。"""

from __future__ import annotations

from typing import Any

import ig_sender as _ig
from impl.cdp_base import CDPBasedSender


class IGSender(CDPBasedSender):
    """Instagram 消息发送器，继承 CDPBasedSender 模板方法。"""

    @property
    def platform_id(self) -> str:
        return "instagram"

    @property
    def inbox_url(self) -> str:
        return "https://www.instagram.com/direct/inbox/"

    async def _find_and_click_contact(self, conn: Any, name: str) -> dict:
        return await _ig.find_and_click_contact(conn, name)

    async def _send_message_in_thread(self, conn: Any, message: str) -> dict:
        return await _ig.send_message(conn, message)

    async def _send_via_fallback(self, conn: Any, contact_name: str, message: str) -> dict | None:
        return await _ig.send_via_profile(conn, contact_name, message)
