"""tests/mocks.py -- 所有 ABC 的内存 Mock 实现，用于单元测试。"""

from __future__ import annotations

import asyncio
from typing import Any

from interfaces import (
    BrowserAutomation, ContactStore, MessageSyncer,
    NotificationChannel, PlatformMonitor, PlatformSender,
    RelationshipTracker, SuggestionEngine,
)
from models import (
    CheckResult, Contact, Conversation, InterestLevel, Message,
    NewMessage, NotificationEvent, OpenerContext, RelationshipAnalysis,
    RelationshipStage, SendResult, StageInfo, SuggestionContext,
    SyncMode, SyncResult, UserAction,
)


# ── MockContactStore ──

class MockContactStore(ContactStore):
    def __init__(self):
        self._contacts: dict[str, Contact] = {}
        self._messages: dict[str, list[Message]] = {}
        self._message_counter = 0

    def add_contact(self, username, display_name=None, platform="instagram", **kwargs):
        c = Contact(
            username=username,
            display_name=display_name or username,
            platform=platform,
        )
        self._contacts[f"{username}__{platform}"] = c
        return c

    def get_contact(self, username, platform="instagram"):
        return self._contacts.get(f"{username}__{platform}")

    def update_contact(self, username, platform="instagram", **kwargs):
        key = f"{username}__{platform}"
        old = self._contacts.get(key)
        if not old:
            return None
        # 通过 dataclasses.replace 不可用（frozen），重新构造
        fields = {f.name: getattr(old, f.name) for f in old.__dataclass_fields__.values()}
        fields.update(kwargs)
        new = Contact(**fields)
        self._contacts[key] = new
        return new

    def delete_contact(self, username, platform="instagram"):
        key = f"{username}__{platform}"
        if key in self._contacts:
            del self._contacts[key]
            return True
        return False

    def list_contacts(self, category=None, tag=None, platform=None):
        results = []
        for c in self._contacts.values():
            if platform and c.platform != platform:
                continue
            if category and c.category != category:
                continue
            if tag and tag not in c.tags:
                continue
            results.append(c)
        return results

    def search_contacts(self, keyword):
        kw = keyword.lower()
        return [
            c for c in self._contacts.values()
            if kw in c.username.lower() or kw in c.display_name.lower()
        ]

    def contact_exists(self, username, platform="instagram"):
        return f"{username}__{platform}" in self._contacts

    def add_message(self, username, sender, content, msg_type="text",
                    timestamp=None, sync_source="inbox_preview", platform="instagram"):
        self._message_counter += 1
        msg = Message(
            id=str(self._message_counter),
            sender=sender,
            content=content,
            timestamp=timestamp or "",
        )
        key = f"{username}__{platform}"
        if key not in self._messages:
            self._messages[key] = []
        self._messages[key].append(msg)
        return msg

    def get_messages(self, username, limit=50, platform="instagram"):
        key = f"{username}__{platform}"
        return self._messages.get(key, [])[-limit:]

    def get_known_fingerprints(self, username, limit=200, platform="instagram"):
        key = f"{username}__{platform}"
        return {m.fingerprint for m in self._messages.get(key, [])[-limit:]} - {""}

    def get_latest_message(self, username, platform="instagram"):
        key = f"{username}__{platform}"
        msgs = self._messages.get(key, [])
        return msgs[-1] if msgs else None

    def get_due_contacts(self):
        return [c for c in self._contacts.values()
                if c.interest_level != InterestLevel.NONE]

    def get_stats(self):
        return {
            "total_contacts": len(self._contacts),
            "total_messages": sum(len(v) for v in self._messages.values()),
        }


# ── MockNotificationChannel ──

class MockNotificationChannel(NotificationChannel):
    def __init__(self):
        self.notifications: list[NotificationEvent] = []
        self._queue: asyncio.Queue[UserAction] = asyncio.Queue()
        self.system_messages: list[str] = []
        self._started = False

    async def notify(self, event):
        self.notifications.append(event)

    async def get_pending_action(self, timeout=1.0):
        try:
            return await asyncio.wait_for(self._queue.get(), timeout=timeout)
        except asyncio.TimeoutError:
            return None

    async def send_system_message(self, text):
        self.system_messages.append(text)

    async def start(self):
        self._started = True

    async def stop(self):
        self._started = False

    def enqueue_action(self, action: UserAction):
        self._queue.put_nowait(action)


# ── MockBrowserAutomation ──

class MockBrowserAutomation(BrowserAutomation):
    def __init__(self):
        self._locks: dict[str, asyncio.Lock] = {}
        self.connect_count = 0
        self.close_count = 0
        self._js_results: dict[str, Any] = {}
        self._login_ok = True
        self._browser_ok = True

    def _get_lock(self, lock_id: str) -> asyncio.Lock:
        if lock_id not in self._locks:
            self._locks[lock_id] = asyncio.Lock()
        return self._locks[lock_id]

    async def ensure_browser(self) -> bool:
        return self._browser_ok

    async def connect(self, target_id=None) -> Any:
        self.connect_count += 1
        return MockConnection(self)

    async def navigate(self, connection, url, wait=5):
        pass

    async def execute_js(self, connection, expression, timeout=30):
        return self._js_results.get("default", "[]")

    async def execute_js_with_args(self, connection, function_declaration,
                                    args=None, timeout=30):
        return self._js_results.get("with_args", None)

    async def screenshot(self, connection, path=None):
        return "/tmp/mock_screenshot.png"

    async def check_login(self, connection) -> bool:
        return self._login_ok

    async def dismiss_popups(self, connection):
        pass

    async def acquire_lock(self, lock_id="default"):
        await self._get_lock(lock_id).acquire()

    def release_lock(self, lock_id="default"):
        self._get_lock(lock_id).release()


class MockConnection:
    """Mock WebSocket connection with close tracking."""

    def __init__(self, browser: MockBrowserAutomation):
        self._browser = browser

    async def close(self):
        self._browser.close_count += 1


# ── MockPlatformMonitor ──

class MockPlatformMonitor(PlatformMonitor):
    def __init__(self, fake_messages: list[NewMessage] | None = None):
        self._fake_messages = fake_messages or []

    async def check_for_new(self) -> CheckResult:
        return CheckResult(
            new_messages=tuple(self._fake_messages),
            login_ok=True,
        )

    async def scrape_inbox(self) -> list[Conversation]:
        return []

    async def scrape_inbox_full(self, max_scrolls=15) -> list[Conversation]:
        return []


# ── MockPlatformSender ──

class MockPlatformSender(PlatformSender):
    def __init__(self):
        self.sent: list[tuple[str, str]] = []

    async def reply_to(self, contact_name, message) -> SendResult:
        self.sent.append((contact_name, message))
        return SendResult(success=True, contact=contact_name, message=message, via="mock")


# ── MockSuggestionEngine ──

class MockSuggestionEngine(SuggestionEngine):
    def __init__(self, suggestions: list[str] | None = None):
        self._suggestions = suggestions or ["建议1", "建议2", "建议3"]

    async def get_suggestions(self, context: SuggestionContext) -> list[str]:
        return self._suggestions

    async def get_proactive_opener(self, context: OpenerContext) -> list[str]:
        return ["开场白1", "开场白2"]

    async def analyze_relationship(self, contact_name, conversation_history):
        return RelationshipAnalysis()


# ── MockRelationshipTracker ──

class MockRelationshipTracker(RelationshipTracker):
    def __init__(self, due_contacts: list[Contact] | None = None):
        self._due = due_contacts or []

    async def get_due_contacts(self):
        return self._due

    def get_stage_info(self, stage):
        return StageInfo(label="新认识", emoji="✨", interval_h=72, style="轻松")

    def format_last_chat_ago(self, contact):
        return "3天前"

    def get_time_context(self):
        return "工作日 下午"


# ── MockMessageSyncer ──

class MockMessageSyncer(MessageSyncer):
    """Mock MessageSyncer that records all calls."""

    def __init__(self):
        self.sync_calls: list[dict] = []
        self.run_mode = SyncMode.NORMAL
        self._first_run_result = {"synced": 0, "total_messages": 0}
        self._recovery_result = {"synced": 0, "total_messages": 0}

    async def sync_conversation(self, display_name, thread_id="",
                                 max_scrolls=None, max_messages=200,
                                 timeout=None) -> SyncResult:
        self.sync_calls.append({
            "display_name": display_name,
            "thread_id": thread_id,
        })
        return SyncResult(success=True, new_messages=0)

    def determine_run_mode(self) -> SyncMode:
        return self.run_mode

    async def first_run_sync(self, notify_callback=None) -> dict:
        return self._first_run_result

    async def recovery_sync(self, mode=SyncMode.RECOVERY_LIGHT,
                             notify_callback=None) -> dict:
        return self._recovery_result
