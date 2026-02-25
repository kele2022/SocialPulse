"""impl/platforms/ig/syncer.py -- IGMessageSyncer: IG 消息深度同步器。"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import re
import time
from datetime import datetime

import cdp_core
from config import CONFIG
from impl.contacts_db_impl import message_fingerprint
from impl.platforms.ig.scripts import (
    FIND_CONTACT_JS, SCRAPE_INBOX_JS, SCROLL_INBOX_JS,
    SCROLL_INBOX_TOP_JS, SCROLL_UP_JS, THREAD_SCRAPE_JS,
)
from interfaces import BrowserAutomation, ContactStore, MessageSyncer
from models import SyncMode, SyncResult

logger = logging.getLogger(__name__)

_SYNC_STATE_PATH = CONFIG["sync_state_path"]


class IGMessageSyncer(MessageSyncer):
    """Instagram 消息深度同步器。"""

    def __init__(self, browser: BrowserAutomation, contacts: ContactStore):
        self._browser = browser
        self._contacts = contacts

    # ── MessageSyncer ABC 实现 ──

    async def sync_conversation(
        self,
        display_name: str,
        thread_id: str = "",
        max_scrolls: int | None = None,
        max_messages: int = 200,
        timeout: int | None = None,
    ) -> SyncResult:
        conn = await self._browser.connect()
        try:
            # IG 分栏布局：只要在 /direct/ 下（包括 /direct/t/XXXXX/），
            # 左侧对话列表始终可见，不需要导航回 /direct/inbox/
            current_url = await self._browser.execute_js(
                conn, "window.location.href"
            ) or ""
            if "instagram.com/direct" not in current_url:
                await self._browser.navigate(
                    conn, "https://www.instagram.com/direct/inbox/", 10,
                )
            else:
                await asyncio.sleep(1)
            result = await self._sync_one(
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
        state = _load_sync_state()
        last_sync = state.get("last_global_sync", "")
        if not last_sync:
            return SyncMode.FIRST_RUN
        try:
            last_time = datetime.fromisoformat(last_sync)
        except (ValueError, TypeError):
            return SyncMode.FIRST_RUN

        gap_hours = (datetime.now() - last_time).total_seconds() / 3600
        if gap_hours < 0.5:
            return SyncMode.NORMAL
        elif gap_hours < 24:
            return SyncMode.RECOVERY_LIGHT
        else:
            return SyncMode.RECOVERY_DEEP

    async def first_run_sync(self, notify_callback=None) -> dict:
        if not await self._browser.ensure_browser():
            return {"synced": 0, "total_messages": 0}

        conn = await self._browser.connect()
        try:
            await self._browser.navigate(
                conn, "https://www.instagram.com/direct/inbox/", 10,
            )
            if not await self._browser.check_login(conn):
                logger.warning("IG not logged in, skipping first run sync")
                return {"synced": 0, "total_messages": 0}

            max_convs = CONFIG["first_run_max_conversations"]
            max_msgs = CONFIG["first_run_max_messages"]
            max_scrolls = CONFIG["first_run_max_scrolls"]
            batch_size = CONFIG["first_run_batch_size"]
            inbox_max_scrolls = CONFIG.get("first_run_inbox_max_scrolls", 15)

            logger.info(f"=== First Run Sync: up to {max_convs} conversations ===")

            if notify_callback:
                await notify_callback(
                    f"\U0001f504 首次同步开始\n正在抓取最近 {max_convs} 个对话的历史消息...\n预计耗时 15-20 分钟"
                )

            conversations = await self._scrape_inbox_full(conn, max_scrolls=inbox_max_scrolls)
            if not conversations:
                return {"synced": 0, "total_messages": 0}

            to_sync = conversations[:max_convs]
            total_synced = 0
            total_messages = 0

            for i, conv in enumerate(to_sync):
                name = conv.get("display_name", "?")
                tid = conv.get("thread_id", "")

                logger.info(f"First run sync [{i+1}/{len(to_sync)}]: {name}")
                result = await self._sync_one(
                    conn, name, thread_id=tid,
                    max_scrolls=max_scrolls, max_messages=max_msgs,
                    timeout=CONFIG["deep_sync_timeout"],
                )
                if result["success"]:
                    total_synced += 1
                    total_messages += result["new_messages"]

                if notify_callback and (i + 1) % batch_size == 0:
                    await notify_callback(f"\u23f3 同步进度: {i+1}/{len(to_sync)} 个对话完成")

                if i < len(to_sync) - 1:
                    delay = random.uniform(
                        CONFIG["deep_sync_between_chats_min"],
                        CONFIG["deep_sync_between_chats_max"],
                    )
                    if (i + 1) % batch_size == 0:
                        delay = random.uniform(
                            CONFIG["first_run_batch_pause_min"],
                            CONFIG["first_run_batch_pause_max"],
                        )
                    await asyncio.sleep(delay)

            state = _load_sync_state()
            state["last_global_sync"] = datetime.now().isoformat()
            _save_sync_state(state)

            if notify_callback:
                await notify_callback(
                    f"\u2705 首次同步完成\n联系人: {total_synced} 个\n消息总数: {total_messages} 条"
                )

            return {"synced": total_synced, "total_messages": total_messages}
        finally:
            await conn.close()

    async def recovery_sync(
        self, mode: SyncMode = SyncMode.RECOVERY_LIGHT, notify_callback=None,
    ) -> dict:
        if not await self._browser.ensure_browser():
            return {"synced": 0, "total_messages": 0}

        conn = await self._browser.connect()
        try:
            await self._browser.navigate(
                conn, "https://www.instagram.com/direct/inbox/", 10,
            )
            if not await self._browser.check_login(conn):
                logger.warning("IG not logged in, skipping recovery sync")
                return {"synced": 0, "total_messages": 0}

            mode_str = mode.value
            max_scrolls = (
                CONFIG["recovery_max_scrolls_light"]
                if mode_str == "recovery_light"
                else CONFIG["recovery_max_scrolls_deep"]
            )
            total_timeout = CONFIG["recovery_timeout"]

            state = _load_sync_state()
            last_sync = state.get("last_global_sync", "unknown")
            logger.info(f"=== Recovery Sync ({mode_str}): last sync at {last_sync} ===")

            if notify_callback:
                await notify_callback(f"\U0001f504 停机恢复同步中...\n上次同步: {last_sync}")

            conversations = await self._scrape_inbox_full(conn, max_scrolls=10)
            if not conversations:
                return {"synced": 0, "total_messages": 0}

            # 加载上次收件箱状态用于对比
            last_state = self._load_ig_last_state()
            old_convs = last_state.get("conversations", {})

            changed = []
            for conv in conversations:
                name = conv.get("display_name", "")
                old = old_convs.get(name, {})
                if (conv.get("last_message") != old.get("last_message", "")
                        and conv.get("snippet_sender") == "them"):
                    changed.append(conv)

            if mode_str == "recovery_deep":
                top_names = {c.get("display_name") for c in changed}
                for conv in conversations[:10]:
                    if conv.get("display_name") not in top_names:
                        changed.append(conv)

            total_synced = 0
            total_messages = 0
            start = time.time()

            for i, conv in enumerate(changed):
                if time.time() - start > total_timeout:
                    break

                name = conv.get("display_name", "?")
                tid = conv.get("thread_id", "")
                result = await self._sync_one(conn, name, thread_id=tid, max_scrolls=max_scrolls)
                if result["success"]:
                    total_synced += 1
                    total_messages += result["new_messages"]

                if i < len(changed) - 1:
                    await asyncio.sleep(random.uniform(
                        CONFIG["deep_sync_between_chats_min"],
                        CONFIG["deep_sync_between_chats_max"],
                    ))

            state["last_global_sync"] = datetime.now().isoformat()
            _save_sync_state(state)

            if notify_callback:
                await notify_callback(
                    f"\u2705 恢复同步完成\n检查对话: {len(changed)} 个\n新消息: {total_messages} 条"
                )

            return {"synced": total_synced, "total_messages": total_messages}
        finally:
            await conn.close()

    # ── 内部方法 ──

    async def _sync_one(
        self, conn, display_name: str, thread_id: str = "",
        max_scrolls: int | None = None, max_messages: int = 200,
        timeout: int | None = None,
    ) -> dict:
        """同步单个对话：进入详情页 → 抓取消息 → 滚动加载更多。"""
        if max_scrolls is None:
            max_scrolls = CONFIG["deep_sync_max_scrolls"]
        if timeout is None:
            timeout = CONFIG["deep_sync_timeout"]

        result = {
            "success": False, "new_messages": 0, "total_scraped": 0,
            "found_breakpoint": False, "thread_id": thread_id, "error": None,
        }

        all_collected = []
        collected_fps = set()

        try:
            if not await self._click_conversation(conn, display_name):
                result["error"] = f"Could not click conversation: {display_name}"
                return result

            if not thread_id:
                thread_id = await self._get_thread_id_from_url(conn)
                result["thread_id"] = thread_id

            known_fps = self._contacts.get_known_fingerprints(display_name)

            scroll_count = 0
            no_change_count = 0
            start_time = time.time()
            found_breakpoint = False

            while True:
                elapsed = time.time() - start_time
                if elapsed > timeout:
                    break
                if scroll_count > max_scrolls:
                    break
                if len(all_collected) >= max_messages:
                    break

                visible = await self._parse_thread_messages(conn)
                new_in_batch = 0

                for msg in visible:
                    ts = msg.get("time_raw", "") or datetime.now().isoformat()
                    fp = message_fingerprint(msg["sender"], msg["content"], ts)

                    if fp in known_fps:
                        found_breakpoint = True
                        break

                    if fp not in collected_fps:
                        msg["fingerprint"] = fp
                        msg["timestamp"] = ts
                        all_collected.append(msg)
                        collected_fps.add(fp)
                        new_in_batch += 1

                if found_breakpoint:
                    break

                if new_in_batch == 0:
                    no_change_count += 1
                    if no_change_count >= 3:
                        break
                else:
                    no_change_count = 0

                scrolled = await self._scroll_up(conn)
                if not scrolled:
                    break
                scroll_count += 1

                wait = random.uniform(
                    CONFIG["deep_sync_scroll_wait_min"],
                    CONFIG["deep_sync_scroll_wait_max"],
                )
                await asyncio.sleep(wait)

            all_collected.reverse()
            stored_count = 0
            for msg in all_collected:
                stored = self._contacts.add_message(
                    display_name,
                    msg["sender"],
                    msg["content"],
                    msg_type=msg.get("type", "text"),
                    timestamp=msg.get("timestamp"),
                    sync_source="thread_scrape",
                )
                if stored:
                    stored_count += 1

            result["success"] = True
            result["new_messages"] = stored_count
            result["total_scraped"] = len(all_collected)
            result["found_breakpoint"] = found_breakpoint
            logger.info(
                f"Synced {display_name}: {stored_count} new / {len(all_collected)} scraped "
                f"(breakpoint={'yes' if found_breakpoint else 'no'})"
            )

        except Exception as e:
            result["error"] = str(e)
            logger.exception(f"Error syncing {display_name}: {e}")
            if all_collected:
                all_collected.reverse()
                for msg in all_collected:
                    self._contacts.add_message(
                        display_name, msg["sender"], msg["content"],
                        msg_type=msg.get("type", "text"),
                        timestamp=msg.get("timestamp"),
                        sync_source="thread_scrape",
                    )
        finally:
            # IG 是分栏布局，左侧对话列表始终可见，不需要导航回去
            await asyncio.sleep(1)

        return result

    async def _parse_thread_messages(self, conn) -> list[dict]:
        """解析当前对话详情页可见消息。"""
        raw = await self._browser.execute_js(conn, THREAD_SCRAPE_JS, timeout=10)
        if not raw:
            return []
        try:
            messages = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return []
        return [m for m in messages if m.get("type") != "date_separator" and m.get("content")]

    async def _get_thread_id_from_url(self, conn) -> str:
        url = await self._browser.execute_js(conn, "window.location.pathname")
        if url and "/direct/t/" in url:
            m = re.search(r"/direct/t/(\d+)/", url)
            if m:
                return m.group(1)
        return ""

    async def _click_conversation(self, conn, display_name: str) -> bool:
        """点击收件箱中的对话进入详情页（使用 FIND_CONTACT_JS）。"""
        # 先把左侧收件箱列表滚动回顶部，确保从头开始搜索
        await self._browser.execute_js(conn, SCROLL_INBOX_TOP_JS, timeout=3)
        await asyncio.sleep(0.5)

        data = await self._find_contact(conn, display_name)
        if data.get("success"):
            await asyncio.sleep(random.uniform(3, 5))
            return True

        for _ in range(15):
            scroll_result = await self._browser.execute_js(conn, SCROLL_INBOX_JS, timeout=5)
            if scroll_result != "scrolled":
                break
            await asyncio.sleep(1)
            data = await self._find_contact(conn, display_name)
            if data.get("success"):
                await asyncio.sleep(random.uniform(3, 5))
                return True

        logger.warning(f"Could not click conversation: {display_name}")
        return False

    async def _find_contact(self, conn, name: str) -> dict:
        """通过 FIND_CONTACT_JS 查找并点击联系人。"""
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

    async def _scroll_up(self, conn) -> bool:
        result = await self._browser.execute_js(conn, SCROLL_UP_JS, timeout=5)
        return result == "scrolled"

    async def _scrape_inbox_full(self, conn, max_scrolls: int = 15) -> list[dict]:
        """带滚动的收件箱抓取，加载所有可见对话。"""
        all_conversations = []
        seen_names = set()
        no_new_count = 0

        for scroll_num in range(max_scrolls + 1):
            raw = await self._browser.execute_js(conn, SCRAPE_INBOX_JS, timeout=15)
            batch = []
            if raw:
                try:
                    batch = json.loads(raw)
                except (json.JSONDecodeError, TypeError):
                    pass

            new_count = 0
            for conv in batch:
                name = conv.get("display_name", "")
                if name and name not in seen_names:
                    all_conversations.append(conv)
                    seen_names.add(name)
                    new_count += 1

            if new_count == 0:
                no_new_count += 1
                if no_new_count >= 2:
                    break
            else:
                no_new_count = 0

            if scroll_num >= max_scrolls:
                break

            scroll_result = await self._browser.execute_js(conn, SCROLL_INBOX_JS, timeout=5)
            if scroll_result != "scrolled":
                break

            await asyncio.sleep(random.uniform(1.5, 2.5))

        logger.info(f"收件箱滚动完成: 共 {len(all_conversations)} 个对话")
        return all_conversations

    @staticmethod
    def _load_ig_last_state() -> dict:
        """加载 IG 收件箱上次状态（用于 recovery 对比）。"""
        state_path = CONFIG["last_state_path"]
        if not os.path.exists(state_path):
            return {"conversations": {}, "checked_at": ""}
        try:
            with open(state_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, IOError):
            return {"conversations": {}, "checked_at": ""}


# ── Sync State 辅助函数 ──

def _load_sync_state() -> dict:
    if not os.path.exists(_SYNC_STATE_PATH):
        return {"last_global_sync": "", "conversations": {}}
    try:
        with open(_SYNC_STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError):
        return {"last_global_sync": "", "conversations": {}}


def _save_sync_state(state: dict):
    tmp = _SYNC_STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.rename(tmp, _SYNC_STATE_PATH)
