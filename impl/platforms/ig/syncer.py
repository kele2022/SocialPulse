"""impl/platforms/ig/syncer.py -- IGMessageSyncer: IG 消息深度同步器。"""

from __future__ import annotations

import logging

import cdp_core
import ig_deep_sync as _sync
from config import CONFIG
from interfaces import BrowserAutomation, ContactStore, MessageSyncer
from models import SyncMode, SyncResult

logger = logging.getLogger(__name__)


class IGMessageSyncer(MessageSyncer):
    """Instagram 消息深度同步器，委托 ig_deep_sync.py。

    关键适配：ws 参数由内部管理，不暴露给外部。
    """

    def __init__(self, browser: BrowserAutomation, contacts: ContactStore):
        self._browser = browser
        self._contacts = contacts

    async def sync_conversation(
        self,
        display_name: str,
        thread_id: str = "",
        max_scrolls: int | None = None,
        max_messages: int = 200,
        timeout: int | None = None,
    ) -> SyncResult:
        """深度同步单个会话。内部创建和关闭 ws 连接。"""
        conn = await self._browser.connect()
        try:
            # 先导航到收件箱
            await self._browser.navigate(
                conn, "https://www.instagram.com/direct/inbox/", 5,
            )
            result = await _sync.sync_conversation(
                conn, display_name,
                thread_id=thread_id,
                max_scrolls=max_scrolls,
                max_messages=max_messages,
                timeout=timeout,
            )
            return SyncResult(
                success=result.get("success", False),
                new_messages=result.get("new_messages", 0),
                total_scraped=result.get("total_scraped", 0),
                found_breakpoint=result.get("found_breakpoint", False),
                thread_id=result.get("thread_id", ""),
                error=result.get("error", "") or "",
            )
        except Exception as e:
            return SyncResult(success=False, error=str(e))
        finally:
            await conn.close()

    def determine_run_mode(self) -> SyncMode:
        mode_str = _sync.determine_run_mode()
        return SyncMode(mode_str)

    async def first_run_sync(self, notify_callback=None) -> dict:
        """首次运行批量同步。内部管理 ws 连接。"""
        if not await self._browser.ensure_browser():
            return {"synced": 0, "total_messages": 0}

        conn = await self._browser.connect()
        try:
            await self._browser.navigate(
                conn, "https://www.instagram.com/direct/inbox/", 7,
            )
            if not await self._browser.check_login(conn):
                logger.warning("IG not logged in, skipping first run sync")
                return {"synced": 0, "total_messages": 0}

            # 创建一个简单的 tg_app 适配器，将 notify_callback 包装为 tg_app 接口
            tg_adapter = _NotifyAdapter(notify_callback) if notify_callback else None
            return await _sync.first_run_sync(conn, tg_app=tg_adapter)
        finally:
            await conn.close()

    async def recovery_sync(
        self, mode: SyncMode = SyncMode.RECOVERY_LIGHT, notify_callback=None,
    ) -> dict:
        """停机恢复同步。内部管理 ws 连接。"""
        if not await self._browser.ensure_browser():
            return {"synced": 0, "total_messages": 0}

        conn = await self._browser.connect()
        try:
            await self._browser.navigate(
                conn, "https://www.instagram.com/direct/inbox/", 7,
            )
            if not await self._browser.check_login(conn):
                logger.warning("IG not logged in, skipping recovery sync")
                return {"synced": 0, "total_messages": 0}

            tg_adapter = _NotifyAdapter(notify_callback) if notify_callback else None
            return await _sync.recovery_sync(conn, tg_app=tg_adapter, mode=mode.value)
        finally:
            await conn.close()


class _NotifyAdapter:
    """将 notify_callback 包装为 ig_deep_sync 期望的 tg_app 接口。"""

    def __init__(self, callback):
        self._callback = callback
        self.bot = self

    async def send_message(self, chat_id, text, **kwargs):
        if self._callback:
            await self._callback(text)
