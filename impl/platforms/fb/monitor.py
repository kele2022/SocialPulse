"""impl/platforms/fb/monitor.py -- FBMonitor: Facebook Messenger 收件箱监控器。"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from config import CONFIG
from impl.cdp_base import CDPBasedMonitor
from models import Conversation

logger = logging.getLogger(__name__)

# Messenger 收件箱抓取 JS 脚本
# DOM 结构与 IG 相似（同 Meta 技术栈），选择器有差异
_FB_SCRAPE_JS = """
(function() {
    let results = [];
    // Messenger 侧边栏对话行：含头像 img 的可点击行
    let rows = document.querySelectorAll('[role="row"], [role="listitem"], [data-testid="mwthreadlist-item"]');
    if (rows.length === 0) {
        // 备用：找所有含头像的按钮区块
        rows = document.querySelectorAll('div[role="button"]');
    }

    let timeRegex = /^(\\d+\\s*(天|周|小时|分钟|秒|[dhmsw]|hr|min|Just now|Yesterday|ago))/i;
    let mePrefix = /^(You:|你[：:]\\s*|You sent )/;

    for (let row of rows) {
        if (!row.querySelector('img')) continue;
        let text = row.innerText.trim();
        if (!text || text.length < 2) continue;

        let lines = text.split('\\n').map(l => l.trim()).filter(l => l.length > 0 && l !== '·');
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

        // 消息预览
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
            data.snippet_sender = '';
            data.last_message = '';
        }

        data.thread_url = data.display_name;
        data.thread_id = '';

        // 尝试从链接提取 thread_id
        var link = row.querySelector('a[href*="/t/"]');
        if (link) {
            var m = link.href.match(/\\/t\\/(\\d+)/);
            if (m) { data.thread_id = m[1]; }
        }

        if (data.display_name) results.push(data);
    }

    return JSON.stringify(results);
})()
"""

# Messenger 侧边栏滚动 JS
_FB_SCROLL_INBOX_JS = """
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


_FB_STATE_PATH = os.path.join(CONFIG.get("base_dir", "."), "state", "fb_last_state.json")


class FBMonitor(CDPBasedMonitor):
    """Facebook Messenger 收件箱监控器，继承 CDPBasedMonitor 模板方法。"""

    @property
    def platform_id(self) -> str:
        return "messenger"

    @property
    def inbox_url(self) -> str:
        return "https://www.messenger.com/"

    def scrape_js(self) -> str:
        return _FB_SCRAPE_JS

    def post_nav_wait(self) -> float:
        return 4.0

    async def _scroll_inbox(self, conn: Any) -> bool:
        result = await self._browser.execute_js(conn, _FB_SCROLL_INBOX_JS, timeout=5)
        return result == "scrolled"

    def _load_last_state(self) -> dict:
        if not os.path.exists(_FB_STATE_PATH):
            return {"conversations": {}, "checked_at": ""}
        try:
            with open(_FB_STATE_PATH, "r", encoding="utf-8") as f:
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

        # 确保 state 目录存在
        os.makedirs(os.path.dirname(_FB_STATE_PATH), exist_ok=True)

        tmp_path = _FB_STATE_PATH + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        os.rename(tmp_path, _FB_STATE_PATH)
