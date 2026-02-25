"""impl/cdp_base.py -- CDP 平台的公共模板方法基类。

    PlatformMonitor (ABC)
        └── CDPBasedMonitor (模板方法 + 公共 CDP 流程)
              ├── IGMonitor (具体实现)
              └── FBMonitor (具体实现)
"""

from __future__ import annotations

import asyncio
import json
import logging
from abc import abstractmethod
from typing import Any

from interfaces import BrowserAutomation, ContactStore, PlatformMonitor, PlatformSender
from models import CheckResult, Conversation, NewMessage, NewMessageKind, SendResult

logger = logging.getLogger(__name__)


class CDPBasedMonitor(PlatformMonitor):
    """基于 CDP 的监控器公共流程（模板方法模式）。

    子类只需实现 3 个抽象属性/方法：
    - inbox_url: 收件箱 URL
    - scrape_js: 返回抓取 JS 脚本
    - platform_id: 平台标识符
    """

    def __init__(self, browser: BrowserAutomation, contacts: ContactStore):
        self._browser = browser
        self._contacts = contacts

    # ── 子类必须实现 ──

    @property
    @abstractmethod
    def platform_id(self) -> str: ...

    @property
    @abstractmethod
    def inbox_url(self) -> str: ...

    @abstractmethod
    def scrape_js(self) -> str: ...

    # ── 子类可选覆盖 ──

    def post_nav_wait(self) -> float:
        return 3.0

    # ── 公共流程（模板方法） ──

    async def check_for_new(self) -> CheckResult:
        await self._browser.acquire_lock(self.platform_id)
        try:
            if not await self._browser.ensure_browser():
                return CheckResult(error="浏览器未就绪")

            conn = await self._browser.connect()
            try:
                await self._browser.navigate(conn, self.inbox_url, self.post_nav_wait())
                await self._browser.dismiss_popups(conn)
                await asyncio.sleep(self.post_nav_wait())

                if not await self._browser.check_login(conn):
                    return CheckResult(error="未登录")

                conversations = await self._scrape_with_connection(conn)
                if not conversations:
                    return CheckResult(error="收件箱为空")

                last_state = self._load_last_state()
                new_msgs = self._detect_new(conversations, last_state)
                self._save_state(conversations)

                for msg in new_msgs:
                    self._contacts.add_message(
                        msg.display_name, msg.display_name,
                        msg.last_message, sync_source="inbox_preview",
                        platform=self.platform_id,
                    )

                return CheckResult(
                    new_messages=tuple(new_msgs),
                    login_ok=True,
                )
            finally:
                await conn.close()
        except Exception as e:
            return CheckResult(error=str(e))
        finally:
            self._browser.release_lock(self.platform_id)

    async def scrape_inbox(self) -> list[Conversation]:
        conn = await self._browser.connect()
        try:
            return await self._scrape_with_connection(conn)
        finally:
            await conn.close()

    async def scrape_inbox_full(self, max_scrolls: int = 15) -> list[Conversation]:
        conn = await self._browser.connect()
        try:
            all_convs: list[Conversation] = []
            seen: set[str] = set()
            no_new = 0
            for i in range(max_scrolls + 1):
                batch = await self._scrape_with_connection(conn)
                added = 0
                for c in batch:
                    if c.display_name not in seen:
                        all_convs.append(c)
                        seen.add(c.display_name)
                        added += 1
                if added == 0:
                    no_new += 1
                    if no_new >= 2:
                        break
                else:
                    no_new = 0
                if i >= max_scrolls:
                    break
                if not await self._scroll_inbox(conn):
                    break
                await asyncio.sleep(2.0)
            return all_convs
        finally:
            await conn.close()

    # ── 内部方法 ──

    async def _scrape_with_connection(self, conn: Any) -> list[Conversation]:
        raw = await self._browser.execute_js(conn, self.scrape_js(), timeout=15)
        if not raw:
            return []
        try:
            items = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return []
        return [
            Conversation(
                display_name=item.get("display_name", ""),
                last_message=item.get("last_message", ""),
                snippet_sender=item.get("snippet_sender", ""),
                relative_time=item.get("relative_time", ""),
                thread_url=item.get("thread_url", ""),
                thread_id=item.get("thread_id", ""),
                platform=self.platform_id,
            )
            for item in items if item.get("display_name")
        ]

    @abstractmethod
    async def _scroll_inbox(self, conn: Any) -> bool: ...

    @abstractmethod
    def _load_last_state(self) -> dict: ...

    @abstractmethod
    def _save_state(self, conversations: list[Conversation]) -> None: ...

    def _detect_new(
        self, current: list[Conversation], last_state: dict,
    ) -> list[NewMessage]:
        old_convs = last_state.get("conversations", {})
        new_msgs: list[NewMessage] = []
        for conv in current:
            key = conv.thread_url or conv.display_name
            if key not in old_convs:
                if conv.snippet_sender == "them":
                    new_msgs.append(NewMessage(
                        display_name=conv.display_name,
                        last_message=conv.last_message,
                        thread_url=conv.thread_url,
                        thread_id=conv.thread_id,
                        platform=self.platform_id,
                        kind=NewMessageKind.NEW_CONVERSATION,
                    ))
            else:
                old = old_convs[key]
                if (conv.last_message != old.get("last_message", "")
                        and conv.snippet_sender == "them"):
                    new_msgs.append(NewMessage(
                        display_name=conv.display_name,
                        last_message=conv.last_message,
                        thread_url=conv.thread_url,
                        thread_id=conv.thread_id,
                        platform=self.platform_id,
                        kind=NewMessageKind.NEW_MESSAGE,
                    ))
        return new_msgs


class CDPBasedSender(PlatformSender):
    """基于 CDP 的发送器公共流程。"""

    def __init__(self, browser: BrowserAutomation, contacts: ContactStore):
        self._browser = browser
        self._contacts = contacts

    @property
    @abstractmethod
    def platform_id(self) -> str: ...

    @property
    @abstractmethod
    def inbox_url(self) -> str: ...

    @abstractmethod
    async def _find_and_click_contact(self, conn: Any, name: str) -> dict: ...

    @abstractmethod
    async def _send_message_in_thread(self, conn: Any, message: str) -> dict: ...

    async def _send_via_fallback(self, conn: Any, contact_name: str, message: str) -> dict | None:
        return None

    async def reply_to(self, contact_name: str, message: str) -> SendResult:
        await self._browser.acquire_lock(self.platform_id)
        try:
            conn = await self._browser.connect()
            try:
                await self._browser.navigate(conn, self.inbox_url, 10)
                await self._browser.dismiss_popups(conn)

                click = await self._find_and_click_contact(conn, contact_name)
                if not click.get("success"):
                    fb_result = await self._send_via_fallback(conn, contact_name, message)
                    if fb_result and fb_result.get("success"):
                        self._contacts.add_message(
                            contact_name, "me", message, platform=self.platform_id,
                        )
                        shot = await self._browser.screenshot(conn)
                        return SendResult(
                            success=True, contact=contact_name,
                            message=message, screenshot=shot, via="profile",
                        )
                    shot = await self._browser.screenshot(conn)
                    return SendResult(
                        success=False,
                        error=f"联系人 '{contact_name}' 未找到",
                        screenshot=shot,
                        available_contacts=tuple(click.get("available", [])),
                    )

                await asyncio.sleep(10)
                send = await self._send_message_in_thread(conn, message)
                if not send.get("success"):
                    shot = await self._browser.screenshot(conn)
                    return SendResult(
                        success=False, error=send.get("error", "发送失败"),
                        screenshot=shot,
                    )

                await asyncio.sleep(2)
                self._contacts.add_message(
                    contact_name, "me", message, platform=self.platform_id,
                )
                shot = await self._browser.screenshot(conn)
                return SendResult(
                    success=True, contact=contact_name,
                    message=message, screenshot=shot, via="inbox",
                )
            finally:
                await conn.close()
        except Exception as e:
            return SendResult(success=False, error=str(e))
        finally:
            self._browser.release_lock(self.platform_id)
