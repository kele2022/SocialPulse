"""impl/cdp_browser.py -- CDPBrowserAutomation: 封装 cdp_core.py 为 BrowserAutomation ABC 实现。"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import websockets

import cdp_core
from config import CONFIG
from interfaces import BrowserAutomation
from impl.tab_manager import TabManager

logger = logging.getLogger(__name__)

# 平台 → 首页 URL 映射（TabManager 用于查找/创建 Tab）
_PLATFORM_URLS: dict[str, str] = {
    "instagram": "https://www.instagram.com/direct/inbox/",
    "tiktok": "https://www.tiktok.com/messages",
    "messenger": "https://www.messenger.com/",
}


class CDPBrowserAutomation(BrowserAutomation):
    """基于 Chrome DevTools Protocol 的浏览器自动化实现。

    委托 cdp_core.py 的所有函数，增加 per-platform 独立锁。
    多平台模式下通过 TabManager 为每个平台分配专属 Tab。
    """

    def __init__(self, use_tab_manager: bool = False):
        self._locks: dict[str, asyncio.Lock] = {}
        self._tab_manager: TabManager | None = None
        if use_tab_manager:
            self._tab_manager = TabManager(cdp_port=CONFIG["cdp_port"])

    def _get_lock(self, lock_id: str) -> asyncio.Lock:
        if lock_id not in self._locks:
            self._locks[lock_id] = asyncio.Lock()
        return self._locks[lock_id]

    async def ensure_browser(self) -> bool:
        return await cdp_core.ensure_chrome()

    async def connect(self, target_id: str | None = None) -> Any:
        """建立 WebSocket 连接。

        - target_id 传入 platform_id（如 "instagram"）时，通过 TabManager 获取专属 Tab
        - 未启用 TabManager 或 target_id 为 None 时，使用默认连接
        """
        if self._tab_manager and target_id:
            url = _PLATFORM_URLS.get(target_id, "")
            if url:
                try:
                    ws_url = await self._tab_manager.ensure_tab(target_id, url)
                    return await websockets.connect(ws_url, max_size=50 * 1024 * 1024)
                except Exception as e:
                    logger.warning(f"TabManager 连接失败 ({target_id}): {e}, 回退到默认连接")
                    self._tab_manager.invalidate(target_id)

        return await cdp_core.connect()

    async def navigate(self, connection: Any, url: str, wait: float = 5) -> None:
        await cdp_core.nav(connection, url, wait)

    async def go_back(self, connection: Any, wait: float = 3) -> bool:
        """浏览器后退，比整页刷新更自然。"""
        return await cdp_core.go_back(connection, wait)

    async def execute_js(self, connection: Any, expression: str, timeout: float = 30) -> Any:
        return await cdp_core.js(connection, expression, timeout=timeout)

    async def execute_js_with_args(
        self, connection: Any, function_declaration: str,
        args: list | None = None, timeout: float = 30,
    ) -> Any:
        return await cdp_core.js_with_args(connection, function_declaration, args, timeout=timeout)

    async def screenshot(self, connection: Any, path: str | None = None) -> str:
        return await cdp_core.screenshot(connection, path)

    async def check_login(self, connection: Any) -> bool:
        return await cdp_core.check_login(connection)

    async def dismiss_popups(self, connection: Any) -> None:
        await cdp_core.dismiss_popups(connection)

    async def acquire_lock(self, lock_id: str = "default") -> None:
        await self._get_lock(lock_id).acquire()

    def release_lock(self, lock_id: str = "default") -> None:
        self._get_lock(lock_id).release()
