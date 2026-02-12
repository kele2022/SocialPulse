"""interfaces.py -- 纯抽象基类，零实现逻辑。"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from models import (
    CheckResult, Contact, Conversation, Message, NewMessage,
    NotificationEvent, OpenerContext, RelationshipAnalysis,
    SendResult, StageInfo, SuggestionContext, SyncMode, SyncResult,
    UserAction,
)


# ── a) 平台监控器 ──

class PlatformMonitor(ABC):
    """监视消息平台收件箱，检测新消息。"""

    @abstractmethod
    async def check_for_new(self) -> CheckResult:
        """完整检查周期：连接 -> 抓取 -> 差异比对 -> 持久化。"""
        ...

    @abstractmethod
    async def scrape_inbox(self) -> list[Conversation]:
        """抓取当前可见的收件箱，不做差异比对。"""
        ...

    @abstractmethod
    async def scrape_inbox_full(self, max_scrolls: int = 15) -> list[Conversation]:
        """滚动加载完整收件箱。"""
        ...


# ── b) 平台发送器 ──

class PlatformSender(ABC):
    """在消息平台上发送消息。"""

    @abstractmethod
    async def reply_to(self, contact_name: str, message: str) -> SendResult:
        """按联系人名称发送消息（完整流程）。"""
        ...


# ── c) 消息同步器 ──

class MessageSyncer(ABC):
    """深度同步会话历史。"""

    @abstractmethod
    async def sync_conversation(
        self,
        display_name: str,
        thread_id: str = "",
        max_scrolls: int | None = None,
        max_messages: int = 200,
        timeout: int | None = None,
    ) -> SyncResult:
        """深度同步单个会话。"""
        ...

    @abstractmethod
    def determine_run_mode(self) -> SyncMode:
        """根据上次同步时间确定同步模式。"""
        ...

    @abstractmethod
    async def first_run_sync(self, notify_callback=None) -> dict:
        """首次运行批量同步。"""
        ...

    @abstractmethod
    async def recovery_sync(
        self, mode: SyncMode = SyncMode.RECOVERY_LIGHT, notify_callback=None,
    ) -> dict:
        """停机恢复同步。"""
        ...


# ── d) 通知渠道 ──

class NotificationChannel(ABC):
    """通知发送 + 用户操作收集。"""

    @abstractmethod
    async def notify(self, event: NotificationEvent) -> None: ...

    @abstractmethod
    async def get_pending_action(self, timeout: float = 1.0) -> UserAction | None: ...

    @abstractmethod
    async def send_system_message(self, text: str) -> None: ...

    @abstractmethod
    async def start(self) -> None: ...

    @abstractmethod
    async def stop(self) -> None: ...


# ── e) 建议引擎 ──

class SuggestionEngine(ABC):
    """AI 回复建议和关系分析。"""

    @abstractmethod
    async def get_suggestions(self, context: SuggestionContext) -> list[str]: ...

    @abstractmethod
    async def get_proactive_opener(self, context: OpenerContext) -> list[str]: ...

    @abstractmethod
    async def analyze_relationship(
        self, contact_name: str, conversation_history: list[Message],
    ) -> RelationshipAnalysis: ...


# ── f) 关系追踪器 ──

class RelationshipTracker(ABC):
    """关系阶段管理和主动联系计划。"""

    @abstractmethod
    async def get_due_contacts(self) -> list[Contact]: ...

    @abstractmethod
    def get_stage_info(self, stage: str) -> StageInfo: ...

    @abstractmethod
    def format_last_chat_ago(self, contact: Contact) -> str: ...

    @abstractmethod
    def get_time_context(self) -> str: ...


# ── g) 联系人存储 ──

class ContactStore(ABC):
    """联系人及消息历史持久化。"""

    @abstractmethod
    def add_contact(self, username: str, display_name: str | None = None,
                    platform: str = "instagram", **kwargs) -> Contact: ...

    @abstractmethod
    def get_contact(self, username: str, platform: str = "instagram") -> Contact | None: ...

    @abstractmethod
    def update_contact(self, username: str, platform: str = "instagram", **kwargs) -> Contact | None: ...

    @abstractmethod
    def delete_contact(self, username: str, platform: str = "instagram") -> bool: ...

    @abstractmethod
    def list_contacts(self, category: str | None = None, tag: str | None = None,
                      platform: str | None = None) -> list[Contact]: ...

    @abstractmethod
    def search_contacts(self, keyword: str) -> list[Contact]: ...

    @abstractmethod
    def contact_exists(self, username: str, platform: str = "instagram") -> bool: ...

    @abstractmethod
    def add_message(
        self, username: str, sender: str, content: str,
        msg_type: str = "text", timestamp: str | None = None,
        sync_source: str = "inbox_preview", platform: str = "instagram",
    ) -> Message | None: ...

    @abstractmethod
    def get_messages(self, username: str, limit: int = 50,
                     platform: str = "instagram") -> list[Message]: ...

    @abstractmethod
    def get_known_fingerprints(self, username: str, limit: int = 200,
                               platform: str = "instagram") -> set[str]: ...

    @abstractmethod
    def get_latest_message(self, username: str,
                           platform: str = "instagram") -> Message | None: ...

    @abstractmethod
    def get_due_contacts(self) -> list[Contact]: ...

    @abstractmethod
    def get_stats(self) -> dict: ...


# ── h) 浏览器自动化 ──

class BrowserAutomation(ABC):
    """底层浏览器控制抽象。"""

    @abstractmethod
    async def ensure_browser(self) -> bool: ...

    @abstractmethod
    async def connect(self, target_id: str | None = None) -> Any:
        """建立连接。target_id 可用于指定 Tab。"""
        ...

    @abstractmethod
    async def navigate(self, connection: Any, url: str, wait: float = 5) -> None: ...

    @abstractmethod
    async def execute_js(self, connection: Any, expression: str, timeout: float = 30) -> Any: ...

    @abstractmethod
    async def execute_js_with_args(
        self, connection: Any, function_declaration: str,
        args: list | None = None, timeout: float = 30,
    ) -> Any: ...

    @abstractmethod
    async def screenshot(self, connection: Any, path: str | None = None) -> str: ...

    @abstractmethod
    async def check_login(self, connection: Any) -> bool: ...

    @abstractmethod
    async def dismiss_popups(self, connection: Any) -> None: ...

    @abstractmethod
    async def acquire_lock(self, lock_id: str = "default") -> None:
        """获取独占锁。lock_id 支持每平台独立锁。"""
        ...

    @abstractmethod
    def release_lock(self, lock_id: str = "default") -> None: ...
