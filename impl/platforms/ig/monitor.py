"""impl/platforms/ig/monitor.py -- IGMonitor: IG 收件箱监控器。"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from config import CONFIG
from impl.cdp_base import CDPBasedMonitor
from impl.platforms.ig.scripts import SCRAPE_INBOX_JS, SCROLL_INBOX_JS
from models import Conversation

logger = logging.getLogger(__name__)


class IGMonitor(CDPBasedMonitor):
    """Instagram 收件箱监控器，继承 CDPBasedMonitor 模板方法。"""

    @property
    def platform_id(self) -> str:
        return "instagram"

    @property
    def inbox_url(self) -> str:
        return "https://www.instagram.com/direct/inbox/"

    def scrape_js(self) -> str:
        return SCRAPE_INBOX_JS

    def post_nav_wait(self) -> float:
        return 3.0

    async def _scroll_inbox(self, conn: Any) -> bool:
        result = await self._browser.execute_js(conn, SCROLL_INBOX_JS, timeout=5)
        return result == "scrolled"

    def _load_last_state(self) -> dict:
        state_path = CONFIG["last_state_path"]
        if not os.path.exists(state_path):
            return {"conversations": {}, "checked_at": ""}
        try:
            with open(state_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            return {"conversations": {}, "checked_at": ""}

    def _save_state(self, conversations: list[Conversation]) -> None:
        state_path = CONFIG["last_state_path"]
        from datetime import datetime
        now = datetime.now().isoformat()

        state = {"conversations": {}, "checked_at": now}
        for conv in conversations:
            key = conv.thread_url or conv.display_name
            if key:
                state["conversations"][key] = {
                    "display_name": conv.display_name,
                    "last_message": conv.last_message,
                    "snippet_sender": conv.snippet_sender,
                    "relative_time": conv.relative_time,
                    "seen_at": now,
                }

        tmp_path = state_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        os.rename(tmp_path, state_path)
