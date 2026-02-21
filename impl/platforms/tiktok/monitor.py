"""impl/platforms/tiktok/monitor.py -- TKMonitor: TikTok 收件箱监控器。"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from config import CONFIG
from impl.cdp_base import CDPBasedMonitor
from impl.platforms.tiktok.scripts import SCRAPE_INBOX_JS, SCROLL_INBOX_JS
from models import Conversation

logger = logging.getLogger(__name__)

_TK_STATE_PATH = os.path.join(CONFIG.get("base_dir", "."), "state", "tiktok_last_state.json")


class TKMonitor(CDPBasedMonitor):
    """TikTok 收件箱监控器，继承 CDPBasedMonitor 模板方法。"""

    @property
    def platform_id(self) -> str:
        return "tiktok"

    @property
    def inbox_url(self) -> str:
        return "https://www.tiktok.com/messages"

    def scrape_js(self) -> str:
        return SCRAPE_INBOX_JS

    def post_nav_wait(self) -> float:
        return 2.0  # JS 内已有 8s 轮询，Python 端无需长等

    async def _scroll_inbox(self, conn: Any) -> bool:
        result = await self._browser.execute_js(conn, SCROLL_INBOX_JS, timeout=5)
        return result == "scrolled"

    def _load_last_state(self) -> dict:
        if not os.path.exists(_TK_STATE_PATH):
            return {"conversations": {}, "checked_at": ""}
        try:
            with open(_TK_STATE_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            return {"conversations": {}, "checked_at": ""}

    def _save_state(self, conversations: list[Conversation]) -> None:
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

        os.makedirs(os.path.dirname(_TK_STATE_PATH), exist_ok=True)

        tmp_path = _TK_STATE_PATH + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        os.rename(tmp_path, _TK_STATE_PATH)
