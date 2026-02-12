"""impl/cdp_browser.py -- CDPBrowserAutomation: 封装 cdp_core.py 为 BrowserAutomation ABC 实现。"""

from __future__ import annotations

import asyncio
from typing import Any

import cdp_core
from interfaces import BrowserAutomation


class CDPBrowserAutomation(BrowserAutomation):
    """基于 Chrome DevTools Protocol 的浏览器自动化实现。

    委托 cdp_core.py 的所有函数，增加 per-platform 独立锁。
    """

    def __init__(self):
        self._locks: dict[str, asyncio.Lock] = {}

    def _get_lock(self, lock_id: str) -> asyncio.Lock:
        if lock_id not in self._locks:
            self._locks[lock_id] = asyncio.Lock()
        return self._locks[lock_id]

    async def ensure_browser(self) -> bool:
        return await cdp_core.ensure_chrome()

    async def connect(self, target_id: str | None = None) -> Any:
        """建立 WebSocket 连接。target_id 暂时忽略（阶段 3 集成 TabManager）。"""
        return await cdp_core.connect()

    async def navigate(self, connection: Any, url: str, wait: float = 5) -> None:
        await cdp_core.nav(connection, url, wait)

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
