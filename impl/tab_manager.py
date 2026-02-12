"""impl/tab_manager.py -- Chrome Tab 生命周期管理。

每平台分配专属 Tab，通过 /json API 查找或创建。
"""

from __future__ import annotations

import asyncio
import json
import logging
import urllib.request
from typing import Any

logger = logging.getLogger(__name__)


class TabManager:
    """管理 Chrome Tab 的创建、复用和清理。

    每平台分配专属 Tab，通过 /json API 查找或创建。
    """

    def __init__(self, cdp_port: int = 9222):
        self._port = cdp_port
        self._tab_cache: dict[str, str] = {}   # platform_id -> ws_url
        self._lock = asyncio.Lock()

    async def ensure_tab(self, platform_id: str, url: str) -> str:
        """获取平台专属 Tab 的 WebSocket URL。

        1. 检查缓存
        2. 验证 Tab 存活（/json 列表中仍存在）
        3. 不存在则创建新 Tab 并导航到 url

        返回 ws_url。
        """
        async with self._lock:
            # 检查缓存
            if platform_id in self._tab_cache:
                ws_url = self._tab_cache[platform_id]
                if await self._tab_alive(ws_url):
                    return ws_url

            # 尝试在现有 Tab 中查找（按 URL 前缀匹配）
            pages = await self._list_pages()
            for page in pages:
                if page.get("url", "").startswith(url.rstrip("/")):
                    ws_url = page.get("webSocketDebuggerUrl", "")
                    if ws_url:
                        self._tab_cache[platform_id] = ws_url
                        return ws_url

            # 创建新 Tab
            ws_url = await self._create_tab(url)
            self._tab_cache[platform_id] = ws_url
            return ws_url

    async def _list_pages(self) -> list[dict]:
        def _fetch():
            req = urllib.request.Request(f"http://localhost:{self._port}/json")
            with urllib.request.urlopen(req, timeout=5) as resp:
                return json.loads(resp.read().decode())
        return await asyncio.to_thread(_fetch)

    async def _create_tab(self, url: str) -> str:
        def _create():
            encoded = urllib.request.quote(url, safe="/:?=&")
            req = urllib.request.Request(
                f"http://localhost:{self._port}/json/new?{encoded}",
                method="PUT",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                return json.loads(resp.read().decode())
        page = await asyncio.to_thread(_create)
        ws_url = page.get("webSocketDebuggerUrl", "")
        if not ws_url:
            raise ConnectionError("创建 Tab 失败")
        return ws_url

    async def _tab_alive(self, ws_url: str) -> bool:
        pages = await self._list_pages()
        return any(p.get("webSocketDebuggerUrl") == ws_url for p in pages)

    def invalidate(self, platform_id: str) -> None:
        """清除缓存（Tab 崩溃后调用）。"""
        self._tab_cache.pop(platform_id, None)
