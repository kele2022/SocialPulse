# IG-TG Bot 统一架构方案

> 合并自 INTERFACE_DESIGN.md（评分 8/10）与 PLAN_MULTIPLATFORM.md（评分 6/10），
> 以纯 ABC 体系为主干，吸收多平台方案中的实用设计。

---

## 1. 设计原则

| # | 原则 | 说明 |
|---|------|------|
| 1 | **依赖倒置** | 高层编排依赖抽象（ABC），不依赖具体 IG/TG 实现。 |
| 2 | **单一职责** | 每个 ABC 只负责一个关注点：监控、发送、同步、通知、建议、关系、存储、浏览器。 |
| 3 | **异步优先** | 所有 I/O 密集方法使用 `async def`；CPU 辅助函数保持同步。 |
| 4 | **最小数据对象** | 共享数据以 frozen dataclass 传递，禁止原始 dict。 |
| 5 | **纯 ABC + CDP 便利层** | 抽象层为纯签名 ABC（不含业务逻辑）；CDP 便利基类（`CDPBasedMonitor` / `CDPBasedSender` / `CDPBasedSyncer`）作为 ABC 与具体实现之间的中间层，封装模板方法与公共 CDP 流程，但不污染 ABC 层。 |
| 6 | **构造函数 DI + 平台注册** | 编排器通过构造函数注入接收依赖；平台注册表负责按名称发现和实例化平台实现，工厂函数作为组合根。 |
| 7 | **渐进迁移** | 每个阶段可独立验证、回退，不做高风险一次性重写。 |
| 8 | **平台可扩展** | 添加新平台只需：编写平台实现类 + 注册到 registry，编排器代码零修改。 |

---

## 2. 数据模型

所有模型位于 `models.py`。

### 2.1 修复项

相对于 INTERFACE_DESIGN 原文档的修复：

| 问题 | 修复 |
|------|------|
| `CheckResult.new_messages: list[NewMessage]` — frozen dataclass 中使用 mutable `list` 默认值 | 改为 `tuple[NewMessage, ...]`，默认 `()` |
| `NotificationEvent.extra: dict` — frozen dataclass 中使用 mutable `dict` | 改为 `tuple[tuple[str, Any], ...]`，默认 `()` |
| `UserAction.extra: dict` — 同上 | 同上 |
| `SuggestionContext` / `OpenerContext` 为非 frozen，其中的 `list` 无问题 | 保持不变 |
| `NewMessage` 缺少 `thread_id` | 增加 `thread_id: str = ""` |
| `NewMessage` 缺少 `platform` | 增加 `platform: str = "instagram"` |
| `Conversation` 缺少 `platform` | 增加 `platform: str = "instagram"` |

### 2.2 完整模型

```python
"""models.py -- 系统共享数据模型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


# ---------------------------------------------------------------------------
# 枚举
# ---------------------------------------------------------------------------

class InterestLevel(str, Enum):
    NONE = "none"
    INTERESTED = "interested"
    HOT = "hot"


class RelationshipStage(str, Enum):
    NEW = "new"
    FLIRTING = "flirting"
    DATING = "dating"


class SyncMode(str, Enum):
    FIRST_RUN = "first_run"
    NORMAL = "normal"
    RECOVERY_LIGHT = "recovery_light"
    RECOVERY_DEEP = "recovery_deep"


class MessageType(str, Enum):
    TEXT = "text"
    MEDIA = "media"


class SyncSource(str, Enum):
    INBOX_PREVIEW = "inbox_preview"
    THREAD_SCRAPE = "thread_scrape"


class NewMessageKind(str, Enum):
    NEW_CONVERSATION = "new_conversation"
    NEW_MESSAGE = "new_message"


# ---------------------------------------------------------------------------
# 核心数据对象（全部 frozen，mutable 字段已修复）
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Message:
    """单条聊天消息。"""
    id: str
    sender: str                       # "me" | 联系人 display_name
    content: str
    type: MessageType = MessageType.TEXT
    timestamp: str = ""               # ISO 8601
    fingerprint: str = ""
    sync_source: SyncSource = SyncSource.INBOX_PREVIEW


@dataclass(frozen=True)
class Contact:
    """联系人。"""
    username: str                     # 平台用户名（contacts_db 主键）
    display_name: str
    nickname: str = ""
    notes: str = ""
    tags: tuple[str, ...] = ()        # 冻结安全
    category: str = "friend"
    avatar_url: str = ""
    platform: str = "instagram"
    interest_level: InterestLevel = InterestLevel.NONE
    relationship_stage: RelationshipStage = RelationshipStage.NEW
    proactive_interval_hours: int = 72
    last_chat_at: str = ""
    last_proactive_at: str = ""
    last_reminded_at: str = ""
    message_count: int = 0
    created_at: str = ""
    updated_at: str = ""


@dataclass(frozen=True)
class Conversation:
    """收件箱会话预览。"""
    display_name: str
    last_message: str
    snippet_sender: str               # "me" | "them" | ""
    relative_time: str = ""
    thread_url: str = ""
    thread_id: str = ""
    platform: str = "instagram"


@dataclass(frozen=True)
class NewMessage:
    """新检测到的收到消息。"""
    display_name: str
    last_message: str
    thread_url: str = ""
    thread_id: str = ""               # [修复] 新增
    platform: str = "instagram"       # [修复] 新增
    kind: NewMessageKind = NewMessageKind.NEW_MESSAGE


@dataclass(frozen=True)
class SendResult:
    """发送操作结果。"""
    success: bool
    contact: str = ""
    message: str = ""
    error: str = ""
    screenshot: str = ""
    via: str = ""                     # "inbox" | "profile"
    available_contacts: tuple[str, ...] = ()


@dataclass(frozen=True)
class SyncResult:
    """会话同步操作结果。"""
    success: bool
    new_messages: int = 0
    total_scraped: int = 0
    found_breakpoint: bool = False
    thread_id: str = ""
    error: str = ""


@dataclass(frozen=True)
class CheckResult:
    """完整收件箱检查周期结果。"""
    new_messages: tuple[NewMessage, ...] = ()   # [修复] list -> tuple
    login_ok: bool = False
    error: str = ""


@dataclass(frozen=True)
class RelationshipAnalysis:
    """AI 关系分析结果。"""
    interest_level: InterestLevel = InterestLevel.NONE
    relationship_stage: RelationshipStage = RelationshipStage.NEW


@dataclass(frozen=True)
class StageInfo:
    """关系阶段元数据。"""
    label: str
    emoji: str
    interval_h: int
    style: str


@dataclass
class SuggestionContext:
    """AI 回复建议上下文（非 frozen，可变字段安全）。"""
    contact_name: str
    incoming_message: str
    conversation_history: list[Message] = field(default_factory=list)
    contact: Contact | None = None
    relationship_stage: RelationshipStage = RelationshipStage.NEW
    num_suggestions: int = 3


@dataclass
class OpenerContext:
    """主动开场白上下文。"""
    contact_name: str
    stage: RelationshipStage = RelationshipStage.NEW
    time_context: str = ""
    history: list[Message] = field(default_factory=list)
    contact: Contact | None = None


@dataclass(frozen=True)
class NotificationEvent:
    """通知事件。"""
    event_type: str                   # "new_message" | "proactive_reminder" | "system"
    contact_name: str = ""
    message: str = ""
    suggestions: tuple[str, ...] = ()
    contact: Contact | None = None
    openers: tuple[str, ...] = ()
    extra: tuple[tuple[str, Any], ...] = ()   # [修复] dict -> tuple of pairs


@dataclass(frozen=True)
class UserAction:
    """用户操作。"""
    action: str                       # "reply" | "custom" | "skip" | "later" | "refresh"
    contact: str = ""
    message: str = ""
    extra: tuple[tuple[str, Any], ...] = ()   # [修复] dict -> tuple of pairs
```

---

## 3. 抽象层

分为两层：**纯 ABC 层**（`interfaces.py`）和 **CDP 便利基类层**（`cdp_base.py`）。

### 3.1 纯 ABC 层 — interfaces.py

8 个 ABC，只定义方法签名，不含任何实现逻辑。WebSocket 连接等细节完全封装在实现内部，不出现在签名中。

```python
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
```

### 3.2 CDP 便利基类层 — cdp_base.py

解决 MULTIPLATFORM 方案中模板方法的需求，但**不污染 ABC 层**。位于 ABC 与具体实现之间，属于 `impl/` 目录。

```python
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

    公共流程（check_for_new / scrape_inbox）由本类提供。
    ws 连接由内部 BrowserAutomation 管理，不暴露给外部。
    """

    def __init__(self, browser: BrowserAutomation, contacts: ContactStore):
        self._browser = browser
        self._contacts = contacts

    # ── 子类必须实现 ──

    @property
    @abstractmethod
    def platform_id(self) -> str:
        """平台标识，如 "instagram", "messenger"。"""
        ...

    @property
    @abstractmethod
    def inbox_url(self) -> str:
        """收件箱页面 URL。"""
        ...

    @abstractmethod
    def scrape_js(self) -> str:
        """返回收件箱抓取 JS 脚本。"""
        ...

    # ── 子类可选覆盖 ──

    def post_nav_wait(self) -> float:
        """导航后等待时间（秒），默认 3.0。"""
        return 3.0

    # ── 公共流程（模板方法） ──

    async def check_for_new(self) -> CheckResult:
        """完整检查周期。ws 连接在内部创建和关闭。"""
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
        """不带差异比对的收件箱抓取。"""
        conn = await self._browser.connect()
        try:
            return await self._scrape_with_connection(conn)
        finally:
            await conn.close()

    async def scrape_inbox_full(self, max_scrolls: int = 15) -> list[Conversation]:
        """带滚动的完整收件箱抓取（子类可覆盖滚动逻辑）。"""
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
        """用已有连接执行 scrape_js 并解析为 Conversation 列表。"""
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
    async def _scroll_inbox(self, conn: Any) -> bool:
        """滚动收件箱侧边栏，返回是否成功滚动。"""
        ...

    @abstractmethod
    def _load_last_state(self) -> dict:
        """加载上次状态。"""
        ...

    @abstractmethod
    def _save_state(self, conversations: list[Conversation]) -> None:
        """保存当前状态。"""
        ...

    def _detect_new(
        self, current: list[Conversation], last_state: dict,
    ) -> list[NewMessage]:
        """差异比对检测新消息（公共逻辑）。"""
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
    """基于 CDP 的发送器公共流程。

    子类只需实现：
    - platform_id
    - inbox_url
    - _find_and_click_contact(conn, name)
    - _send_message_in_thread(conn, message)
    """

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
        """备用发送方式（如 IG 通过用户主页），默认无。子类可覆盖。"""
        return None

    async def reply_to(self, contact_name: str, message: str) -> SendResult:
        """完整发送流程。"""
        await self._browser.acquire_lock(self.platform_id)
        try:
            conn = await self._browser.connect()
            try:
                await self._browser.navigate(conn, self.inbox_url, 4)
                await self._browser.dismiss_popups(conn)

                click = await self._find_and_click_contact(conn, contact_name)
                if not click.get("success"):
                    # 尝试 fallback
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

                await asyncio.sleep(3)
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
```

### 3.3 层次关系总结

```
interfaces.py (纯 ABC，零逻辑)
    PlatformMonitor          PlatformSender          MessageSyncer
    NotificationChannel      SuggestionEngine        RelationshipTracker
    ContactStore             BrowserAutomation

impl/cdp_base.py (CDP 模板方法，公共流程)
    CDPBasedMonitor          CDPBasedSender          (CDPBasedSyncer 同理)
        ↓                       ↓
impl/platforms/ig/           impl/platforms/fb/
    IGMonitor                   FBMonitor
    IGSender                    FBSender
```

---

## 4. 依赖注入 + 平台注册

### 4.1 平台注册表

```python
"""impl/registry.py -- 平台注册表。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Type

from interfaces import PlatformMonitor, PlatformSender, MessageSyncer


@dataclass
class PlatformEntry:
    monitor_cls: Type[PlatformMonitor]
    sender_cls: Type[PlatformSender]
    syncer_cls: Type[MessageSyncer] | None = None


_REGISTRY: dict[str, PlatformEntry] = {}


def register(platform_id: str, entry: PlatformEntry) -> None:
    _REGISTRY[platform_id] = entry


def get_entry(platform_id: str) -> PlatformEntry:
    if platform_id not in _REGISTRY:
        raise KeyError(f"未注册的平台: {platform_id}")
    return _REGISTRY[platform_id]


def list_platforms() -> list[str]:
    return list(_REGISTRY.keys())


# 默认注册（模块加载时执行）
def _auto_register():
    from impl.platforms.ig.monitor import IGMonitor
    from impl.platforms.ig.sender import IGSender
    from impl.platforms.ig.syncer import IGMessageSyncer

    register("instagram", PlatformEntry(
        monitor_cls=IGMonitor,
        sender_cls=IGSender,
        syncer_cls=IGMessageSyncer,
    ))

_auto_register()
```

### 4.2 工厂函数 + 构造函数 DI

```python
"""orchestrator.py -- 编排器 + 工厂组合根。"""

from __future__ import annotations

from interfaces import (
    BrowserAutomation, ContactStore, MessageSyncer, NotificationChannel,
    PlatformMonitor, PlatformSender, RelationshipTracker, SuggestionEngine,
)
from models import (
    CheckResult, NotificationEvent, OpenerContext, SuggestionContext, UserAction,
)


class Orchestrator:
    """编排所有子系统，仅依赖 ABC 接口。"""

    def __init__(
        self,
        monitors: dict[str, PlatformMonitor],   # platform_id -> monitor
        senders: dict[str, PlatformSender],      # platform_id -> sender
        syncers: dict[str, MessageSyncer],       # platform_id -> syncer
        notifier: NotificationChannel,
        suggestions: SuggestionEngine,
        relationships: RelationshipTracker,
        contacts: ContactStore,
        browser: BrowserAutomation,
    ):
        self.monitors = monitors
        self.senders = senders
        self.syncers = syncers
        self.notifier = notifier
        self.suggestions = suggestions
        self.relationships = relationships
        self.contacts = contacts
        self.browser = browser
        self._running = True

    async def poll_once(self, platform_id: str):
        """单平台一次轮询。"""
        monitor = self.monitors[platform_id]
        result = await monitor.check_for_new()
        if result.error:
            return
        for msg in result.new_messages:
            history = self.contacts.get_messages(msg.display_name, platform=platform_id)
            contact = self.contacts.get_contact(msg.display_name, platform=platform_id)
            stage = contact.relationship_stage if contact else "new"
            ctx = SuggestionContext(
                contact_name=msg.display_name,
                incoming_message=msg.last_message,
                conversation_history=history,
                contact=contact,
                relationship_stage=stage,
            )
            suggestions = await self.suggestions.get_suggestions(ctx)
            event = NotificationEvent(
                event_type="new_message",
                contact_name=msg.display_name,
                message=msg.last_message,
                suggestions=tuple(suggestions),
            )
            await self.notifier.notify(event)

    async def reply_consumer(self):
        """统一回复消费循环。"""
        while self._running:
            action = await self.notifier.get_pending_action(timeout=1.0)
            if action and action.action == "reply":
                # 查找联系人所在平台
                platform_id = self._resolve_platform(action.contact)
                sender = self.senders.get(platform_id)
                if sender:
                    result = await sender.reply_to(action.contact, action.message)
                    # 通知结果 ...

    async def relationship_loop(self):
        """关系维护循环。"""
        due = await self.relationships.get_due_contacts()
        for contact in due:
            opener_ctx = OpenerContext(
                contact_name=contact.display_name,
                stage=contact.relationship_stage,
                time_context=self.relationships.get_time_context(),
            )
            openers = await self.suggestions.get_proactive_opener(opener_ctx)
            event = NotificationEvent(
                event_type="proactive_reminder",
                contact_name=contact.display_name,
                contact=contact,
                openers=tuple(openers),
            )
            await self.notifier.notify(event)

    def _resolve_platform(self, contact_name: str) -> str:
        """按联系人名称查找其所在平台。"""
        for pid in self.monitors:
            if self.contacts.contact_exists(contact_name, platform=pid):
                return pid
        return list(self.monitors.keys())[0]  # 默认第一个平台


# ── 工厂函数（组合根） ──

def create_orchestrator(enabled_platforms: list[str] | None = None) -> Orchestrator:
    """组装所有依赖。这是唯一的组合根。"""
    from impl.cdp_browser import CDPBrowserAutomation
    from impl.contacts_db_impl import JSONContactStore
    from impl.tg_bot_impl import TelegramChannel
    from impl.ai_suggest_impl import OpenAISuggestionEngine
    from impl.relationship_impl import DefaultRelationshipTracker
    from impl.registry import get_entry

    from config import CONFIG

    if enabled_platforms is None:
        enabled_platforms = CONFIG.get("enabled_platforms", ["instagram"])

    browser = CDPBrowserAutomation()
    contacts = JSONContactStore()
    notifier = TelegramChannel()
    suggestions = OpenAISuggestionEngine()
    relationships = DefaultRelationshipTracker(contacts=contacts)

    monitors: dict[str, PlatformMonitor] = {}
    senders: dict[str, PlatformSender] = {}
    syncers: dict[str, MessageSyncer] = {}

    for pid in enabled_platforms:
        entry = get_entry(pid)
        monitors[pid] = entry.monitor_cls(browser=browser, contacts=contacts)
        senders[pid] = entry.sender_cls(browser=browser, contacts=contacts)
        if entry.syncer_cls:
            syncers[pid] = entry.syncer_cls(browser=browser, contacts=contacts)

    return Orchestrator(
        monitors=monitors,
        senders=senders,
        syncers=syncers,
        notifier=notifier,
        suggestions=suggestions,
        relationships=relationships,
        contacts=contacts,
        browser=browser,
    )
```

---

## 5. Tab 管理

单 Chrome 实例 + 多 Tab，每平台专属 Tab，互不干扰。

```python
"""impl/tab_manager.py -- Chrome Tab 生命周期管理。"""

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
```

Chrome 多 Tab 天然隔离：

```
Chrome (端口 9222)
├── Tab 1 (instagram)  → ws://localhost:9222/devtools/page/ABC123
├── Tab 2 (messenger)  → ws://localhost:9222/devtools/page/DEF456
└── /json API          → 返回所有 Tab 信息
```

---

## 6. 并发调度

### 6.1 每平台独立锁

```python
# BrowserAutomation.acquire_lock / release_lock 支持 lock_id 参数

# 在 CDPBrowserAutomation 实现中：
class CDPBrowserAutomation(BrowserAutomation):
    def __init__(self):
        self._locks: dict[str, asyncio.Lock] = {}

    def _get_lock(self, lock_id: str) -> asyncio.Lock:
        if lock_id not in self._locks:
            self._locks[lock_id] = asyncio.Lock()
        return self._locks[lock_id]

    async def acquire_lock(self, lock_id: str = "default") -> None:
        await self._get_lock(lock_id).acquire()

    def release_lock(self, lock_id: str = "default") -> None:
        self._get_lock(lock_id).release()
```

效果：IG 轮询和 FB 轮询**并行执行**，各自持有独立锁，互不阻塞。

### 6.2 多平台轮询调度

```python
async def main():
    orch = create_orchestrator()
    await orch.notifier.start()

    tasks = [orch.reply_consumer(), orch.relationship_loop()]

    stagger_delay = 0
    for platform_id in orch.monitors:
        tasks.append(_polling_loop(orch, platform_id, stagger_delay))
        stagger_delay += 30  # 错位启动，间隔 30 秒

    await asyncio.gather(*tasks, return_exceptions=True)


async def _polling_loop(orch: Orchestrator, platform_id: str, initial_delay: float):
    """单平台轮询循环，含错位启动和错误退避。"""
    await asyncio.sleep(initial_delay)
    error_count = 0
    while orch._running:
        try:
            await orch.poll_once(platform_id)
            error_count = 0
        except Exception:
            error_count += 1
        wait = _compute_wait(error_count, platform_id)
        await asyncio.sleep(wait)
```

---

## 7. contacts_db 多平台方案（简化版）

### 7.1 设计决策

| 方案 | 风险 | 选择 |
|------|------|------|
| MULTIPLATFORM: 复合主键 `ig:username` | 高 — 需迁移所有现有数据，所有查询都要适配新格式 | **否** |
| INTERFACE_DESIGN: 主键不变，纯 ABC | 不支持跨平台同名用户 | 需增强 |
| **合并方案: 主键 username 不变，增加 platform 查询参数** | 低 — 向后兼容，渐进式 | **是** |

### 7.2 实现策略

```python
# contacts_db 内部存储结构（JSON 文件）保持不变：
# {
#   "contacts": {
#     "username_a": { "ig_username": "username_a", "platform": "instagram", ... },
#     "username_b": { "ig_username": "username_b", "platform": "messenger", ... }
#   }
# }
#
# 如果出现跨平台同名，用 "username__messenger" 作为存储 key。
# 但对外 API 用 (username, platform) 参数组合查询。

class JSONContactStore(ContactStore):
    """JSON 文件存储，支持 platform 过滤。"""

    def _storage_key(self, username: str, platform: str) -> str:
        """生成存储键。instagram 平台保持原始 username（向后兼容）。"""
        if platform == "instagram":
            return username
        return f"{username}__{platform}"

    def get_contact(self, username: str, platform: str = "instagram") -> Contact | None:
        db = self._load()
        key = self._storage_key(username, platform)
        raw = db["contacts"].get(key)
        if raw:
            return self._to_contact(raw)
        return None

    def list_contacts(self, category=None, tag=None, platform=None) -> list[Contact]:
        db = self._load()
        results = []
        for c in db["contacts"].values():
            if platform and c.get("platform", "instagram") != platform:
                continue
            if category and c.get("category") != category:
                continue
            if tag and tag not in c.get("tags", []):
                continue
            results.append(self._to_contact(c))
        return results
```

### 7.3 迁移

- 阶段 1-2（仅 Instagram）：**零迁移**，所有 platform 参数默认 `"instagram"`，行为与现有完全一致。
- 阶段 3（新增平台）：新平台联系人使用 `username__platform` 键存储，不影响现有 IG 数据。
- 未来（可选）：如需更强的多平台支持，可迁移到 SQLite，每条记录有 `(username, platform)` 复合唯一索引。

### 7.4 跨平台关联（远期）

```python
# Contact 增加可选字段
@dataclass(frozen=True)
class Contact:
    # ... 现有字段 ...
    linked_contacts: tuple[str, ...] = ()   # 如 ("username__messenger",)
```

---

## 8. 配置系统

```python
"""config.py -- 配置中心，支持多平台动态扫描。"""

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")


def _parse_list(value: str) -> list[str]:
    """解析逗号分隔列表: "ig,fb" -> ["instagram", "messenger"]"""
    _ALIASES = {"ig": "instagram", "fb": "messenger"}
    raw = [s.strip() for s in value.split(",") if s.strip()]
    return [_ALIASES.get(s, s) for s in raw]


def _scan_platforms() -> dict[str, dict]:
    """扫描 XX_ENABLED 环境变量，构建平台配置字典。"""
    platforms = {}
    prefix_map = {
        "IG": "instagram",
        "FB": "messenger",
        "WA": "whatsapp",
    }
    for prefix, platform_id in prefix_map.items():
        enabled = os.getenv(f"{prefix}_ENABLED", "false").lower() == "true"
        if enabled:
            platforms[platform_id] = {
                "username": os.getenv(f"{prefix}_USERNAME", ""),
                "check_interval": int(os.getenv(f"{prefix}_CHECK_INTERVAL", "300")),
            }
    return platforms


CONFIG = {
    # 全局
    "cdp_port": int(os.getenv("CDP_PORT", "9222")),
    "chrome_setup_script": os.getenv("CHROME_SETUP_SCRIPT", ""),

    # 启用的平台列表
    "enabled_platforms": _parse_list(os.getenv("ENABLED_PLATFORMS", "ig")),
    "platform_configs": _scan_platforms(),

    # Instagram（向后兼容）
    "ig_username": os.getenv("IG_USERNAME", ""),
    "check_interval": int(os.getenv("CHECK_INTERVAL_SECONDS", "300")),

    # Telegram
    "tg_bot_token": os.getenv("TG_BOT_TOKEN", ""),
    "tg_chat_id": os.getenv("TG_CHAT_ID", ""),

    # OpenAI
    "openai_api_key": os.getenv("OPENAI_API_KEY", ""),
    "openai_base_url": os.getenv("OPENAI_BASE_URL", ""),
    "openai_model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),

    # 轮询
    "max_retries": int(os.getenv("MAX_RETRIES", "3")),
    "retry_delay": int(os.getenv("RETRY_DELAY_SECONDS", "30")),

    # 关系维护
    "relationship_check_interval": int(os.getenv("RELATIONSHIP_CHECK_INTERVAL", "1800")),

    # Deep sync
    "deep_sync_enabled": True,
    "deep_sync_max_per_poll": 2,
    "deep_sync_max_scrolls": 3,
    "deep_sync_scroll_wait_min": 2.0,
    "deep_sync_scroll_wait_max": 4.0,
    "deep_sync_between_chats_min": 8,
    "deep_sync_between_chats_max": 15,
    "deep_sync_timeout": 180,

    # First run
    "first_run_max_conversations": 50,
    "first_run_max_messages": 200,
    "first_run_max_scrolls": 20,
    "first_run_inbox_max_scrolls": 15,
    "first_run_batch_size": 5,
    "first_run_batch_pause_min": 30,
    "first_run_batch_pause_max": 60,

    # Recovery
    "recovery_max_scrolls_light": 5,
    "recovery_max_scrolls_deep": 10,
    "recovery_timeout": 900,

    # 路径
    "base_dir": str(Path(__file__).parent),
    "contacts_db_path": str(Path(__file__).parent / "contacts.json"),
    "last_state_path": str(Path(__file__).parent / "last_state.json"),
    "sync_state_path": str(Path(__file__).parent / "sync_state.json"),
    "log_dir": str(Path(__file__).parent / "logs"),
    "screenshot_dir": str(Path(__file__).parent / "screenshots"),
}
```

`.env` 示例：

```env
ENABLED_PLATFORMS=ig         # 或 "ig,fb"

IG_ENABLED=true
IG_USERNAME=kele.io
IG_CHECK_INTERVAL=300

FB_ENABLED=false
FB_USERNAME=your_name
FB_CHECK_INTERVAL=300

TG_BOT_TOKEN=xxx
TG_CHAT_ID=xxx
OPENAI_API_KEY=xxx
```

---

## 9. 类关系图

```
                        +───────────────────────+
                        │     Orchestrator      │
                        │ (构造函数 DI，仅用 ABC) │
                        +───────────+───────────+
                                    │
       uses (via ABC interfaces)    │
       ┌────────┬────────┬──────────┼──────────┬────────┬────────┬────────┐
       │        │        │          │          │        │        │        │
       ▼        ▼        ▼          ▼          ▼        ▼        ▼        ▼
  Platform   Platform  Message   Notif.    Suggest.  Relat.   Contact  Browser
  Monitor    Sender    Syncer    Channel   Engine    Tracker  Store    Autom.
   (ABC)     (ABC)     (ABC)     (ABC)     (ABC)     (ABC)    (ABC)    (ABC)
       │        │        │          │          │        │        │        │
  ┌────┘   ┌────┘   ┌────┘          │          │        │        │        │
  ▼        ▼        ▼               │          │        │        │        │
CDPBased CDPBased CDPBased          │          │        │        │        │
Monitor  Sender   Syncer            │          │        │        │        │
(模板方法)(模板方法)(模板方法)        │          │        │        │        │
  │  │     │  │     │               │          │        │        │        │
  │  │     │  │     │               │          │        │        │        │
  ▼  ▼     ▼  ▼     ▼               ▼          ▼        ▼        ▼        ▼
 IG  FB   IG  FB    IG            Telegram   OpenAI   Default  JSON    CDP
 Mon Mon  Sen Sen   Syncer        Channel    Engine   Rel.Trk  Store   Browser

             Registry ──────────────────────────────────┐
             (平台名 → Monitor/Sender/Syncer 类)         │
                                                         ▼
                                              create_orchestrator()
                                              (组合根 / 工厂函数)
```

数据通过 frozen dataclass 流转：

```
Message  Contact  Conversation  NewMessage  SendResult  SyncResult
CheckResult  NotificationEvent  UserAction  StageInfo  RelationshipAnalysis
SuggestionContext  OpenerContext
```

依赖流向：

```
IGMonitor ──────→ BrowserAutomation（CDP 操作）
    │──────────→ ContactStore（持久化消息）

IGSender ───────→ BrowserAutomation
    │──────────→ ContactStore

IGMessageSyncer ─→ BrowserAutomation
    │──────────→ ContactStore

TelegramChannel ─→ (独立，Telegram Bot API)
OpenAISuggestionEngine ─→ (独立，OpenAI API)
DefaultRelationshipTracker ─→ ContactStore

TabManager ─────→ CDPBrowserAutomation 内部使用
```

---

## 10. 文件结构

```
IG/
├── models.py                  # 共享数据模型（dataclass + 枚举）
├── interfaces.py              # 8 个纯 ABC
├── orchestrator.py            # Orchestrator 类 + create_orchestrator 工厂
├── config.py                  # 配置中心（支持多平台扫描）
├── main.py                    # 入口：asyncio.run(main())
│
├── impl/
│   ├── __init__.py
│   ├── cdp_base.py            # CDPBasedMonitor / CDPBasedSender / CDPBasedSyncer
│   ├── cdp_browser.py         # CDPBrowserAutomation(BrowserAutomation)
│   ├── tab_manager.py         # TabManager（Chrome Tab 生命周期）
│   ├── registry.py            # 平台注册表
│   ├── contacts_db_impl.py    # JSONContactStore(ContactStore)
│   ├── tg_bot_impl.py         # TelegramChannel(NotificationChannel)
│   ├── ai_suggest_impl.py     # OpenAISuggestionEngine(SuggestionEngine)
│   ├── relationship_impl.py   # DefaultRelationshipTracker(RelationshipTracker)
│   │
│   └── platforms/
│       ├── __init__.py
│       ├── ig/
│       │   ├── __init__.py
│       │   ├── monitor.py     # IGMonitor(CDPBasedMonitor)
│       │   ├── sender.py      # IGSender(CDPBasedSender)
│       │   ├── syncer.py      # IGMessageSyncer(CDPBasedSyncer)
│       │   └── js_scripts.py  # IG 专用 JS 脚本（抓取、滚动等）
│       └── fb/                # 未来
│           ├── __init__.py
│           ├── monitor.py     # FBMonitor(CDPBasedMonitor)
│           ├── sender.py      # FBSender(CDPBasedSender)
│           └── js_scripts.py  # FB 专用 JS 脚本
│
├── state/                     # 各平台独立状态文件
│   ├── ig_last_state.json
│   ├── ig_sync_state.json
│   └── fb_last_state.json     # 未来
│
├── tests/
│   ├── conftest.py            # 共享夹具
│   ├── mocks.py               # 所有 ABC 的内存 Mock
│   ├── test_orchestrator.py
│   ├── test_monitor.py
│   ├── test_sender.py
│   └── test_contacts.py
│
├── docs/
│   ├── ARCHITECTURE.md        # 本文档
│   ├── INTERFACE_DESIGN.md    # 原始设计文档
│   └── PLAN_MULTIPLATFORM.md  # 原始多平台方案
│
│   # 以下为迁移期间保留的旧文件（阶段 4 后删除）
├── cdp_core.py                # → impl/cdp_browser.py
├── ig_monitor.py              # → impl/platforms/ig/monitor.py
├── ig_sender.py               # → impl/platforms/ig/sender.py
├── ig_deep_sync.py            # → impl/platforms/ig/syncer.py
├── tg_bot.py                  # → impl/tg_bot_impl.py
├── ai_suggest.py              # → impl/ai_suggest_impl.py
├── relationship.py            # → impl/relationship_impl.py
└── contacts_db.py             # → impl/contacts_db_impl.py
```

---

## 11. 迁移策略

### 阶段 0：基础准备（零行为变更）

| 步骤 | 动作 | 影响 |
|------|------|------|
| 0.1 | 创建 `models.py`（所有 dataclass + 枚举） | 纯新增 |
| 0.2 | 创建 `interfaces.py`（8 个 ABC） | 纯新增 |
| 0.3 | 创建 `impl/__init__.py` 目录结构 | 纯新增 |
| 0.4 | 编写 `tests/mocks.py`（Mock 实现） | 纯新增 |

**验证**：现有系统完全不受影响，所有旧模块继续正常工作。

**风险**：无。

---

### 阶段 1：封装现有模块（向后兼容）

为每个模块创建具体实现类，**委托给现有函数**，不修改调用方。

| 步骤 | 动作 | 影响 |
|------|------|------|
| 1.1 | 创建 `impl/cdp_browser.py` — 封装 `cdp_core.py` | 纯新增 |
| 1.2 | 创建 `impl/contacts_db_impl.py` — 封装 `contacts_db.py` | 纯新增 |
| 1.3 | 创建 `impl/platforms/ig/monitor.py` — 封装 `ig_monitor.py` | 纯新增 |
| 1.4 | 创建 `impl/platforms/ig/sender.py` — 封装 `ig_sender.py` | 纯新增 |
| 1.5 | 创建 `impl/platforms/ig/syncer.py` — 封装 `ig_deep_sync.py` | 纯新增 |
| 1.6 | 创建 `impl/tg_bot_impl.py` — 封装 `tg_bot.py` | 纯新增 |
| 1.7 | 创建 `impl/ai_suggest_impl.py` — 封装 `ai_suggest.py` | 纯新增 |
| 1.8 | 创建 `impl/relationship_impl.py` — 封装 `relationship.py` | 纯新增 |
| 1.9 | 创建 `impl/cdp_base.py`（CDP 模板基类） | 纯新增 |
| 1.10 | 创建 `impl/registry.py`（平台注册表） | 纯新增 |

示例（委托模式）：

```python
# impl/contacts_db_impl.py
import contacts_db as _db
from interfaces import ContactStore
from models import Contact, Message

class JSONContactStore(ContactStore):
    """封装现有 contacts_db.py 模块函数。"""

    def add_contact(self, username, display_name=None, platform="instagram", **kwargs):
        raw = _db.add_contact(username, display_name, **kwargs)
        return self._to_contact(raw)

    def get_contact(self, username, platform="instagram"):
        raw = _db.get_contact(username)
        return self._to_contact(raw) if raw else None

    def add_message(self, username, sender, content, msg_type="text",
                    timestamp=None, sync_source="inbox_preview", platform="instagram"):
        raw = _db.add_message(username, sender, content, msg_type, timestamp, sync_source)
        return self._to_message(raw) if raw else None

    # ... 其余方法同模式 ...

    @staticmethod
    def _to_contact(raw: dict) -> Contact:
        return Contact(
            username=raw["ig_username"],
            display_name=raw.get("display_name", raw["ig_username"]),
            nickname=raw.get("nickname", ""),
            notes=raw.get("notes", ""),
            tags=tuple(raw.get("tags", [])),
            category=raw.get("category", "friend"),
            platform=raw.get("platform", "instagram"),
            interest_level=raw.get("interest_level", "none"),
            relationship_stage=raw.get("relationship_stage", "new"),
            proactive_interval_hours=raw.get("proactive_interval_hours", 72),
            last_chat_at=raw.get("last_chat_at", ""),
            last_proactive_at=raw.get("last_proactive_at", ""),
            last_reminded_at=raw.get("last_reminded_at", ""),
            message_count=raw.get("message_count", 0),
            created_at=raw.get("created_at", ""),
            updated_at=raw.get("updated_at", ""),
        )

    @staticmethod
    def _to_message(raw: dict) -> Message:
        return Message(
            id=raw["id"],
            sender=raw["sender"],
            content=raw["content"],
            type=raw.get("type", "text"),
            timestamp=raw.get("timestamp", ""),
            fingerprint=raw.get("fingerprint", ""),
            sync_source=raw.get("sync_source", "inbox_preview"),
        )
```

**验证**：新旧两种调用方式并存，产生相同结果。编写集成测试验证。

**风险**：

| 风险 | 缓解 |
|------|------|
| 数据类型转换遗漏（dict -> dataclass） | 每个 `_to_xxx` 方法单独测试 |
| 异步/同步签名不匹配 | contacts_db 本身是同步的，ABC 签名也是同步的，无冲突 |
| 现有 JS 脚本返回值与 Conversation 字段不完全对齐 | 在 `_scrape_with_connection` 中做防御性解析 |

---

### 阶段 1.5：端到端验证（新增阶段）

> 这是原文档低估的关键步骤。阶段 1 只是"能编译"，阶段 1.5 确保"能跑通"。

| 步骤 | 动作 | 说明 |
|------|------|------|
| 1.5.1 | 编写端到端冒烟测试 | 用新类走完一次 `check_for_new -> notify -> reply_to` 全流程 |
| 1.5.2 | 验证 frozen dataclass 序列化 | 确保 Telegram 通知、日志输出兼容 tuple 类型的 `new_messages` |
| 1.5.3 | 验证 `_to_contact` / `_to_message` 覆盖率 | 从真实 `contacts.json` 文件加载数据，断言零字段丢失 |
| 1.5.4 | 验证 CDP 连接生命周期 | `CDPBrowserAutomation.connect()` 返回的连接在 `check_for_new` 和 `reply_to` 全流程中正确打开/关闭 |
| 1.5.5 | 双轨运行对比 | 同时用旧模块和新类执行 `scrape_inbox`，对比结果一致 |

**验证**：冒烟测试全部通过后，再进入阶段 2。

**风险**：

| 风险 | 缓解 |
|------|------|
| frozen dataclass 导致现有代码 `result["new_messages"]` 访问模式失效 | 1.5.2 专项检查，必要时在编排器中适配 |
| CDP 连接泄漏（旧代码手动 `ws.close()`，新代码由基类管理） | 1.5.4 用 Mock 统计 connect/close 调用次数 |
| contacts_db 字段名变化（`ig_username` vs `username`） | 1.5.3 用真实数据文件测试 |

---

### 阶段 2：注入编排器

| 步骤 | 动作 | 影响 |
|------|------|------|
| 2.1 | 重写 `orchestrator.py` 为 `Orchestrator` 类 + 工厂 | **修改现有文件** |
| 2.2 | 创建 `main.py` 作为新入口 | 纯新增 |
| 2.3 | 通知格式适配（tuple vs list） | 修改 tg_bot |

**验证**：用新入口 `python main.py` 启动，完整功能回归。

**风险**：

| 风险 | 缓解 |
|------|------|
| orchestrator.py 是唯一改动的核心文件 | 保留旧 orchestrator 作为 `orchestrator_legacy.py` 备份 |
| tg_bot 的 callback_map 和自定义回复状态需要适配 | 通过 `TelegramChannel` 类完整封装，内部保持原逻辑 |

---

### 阶段 3：启用多平台

| 步骤 | 动作 | 影响 |
|------|------|------|
| 3.1 | 创建 `impl/tab_manager.py` | 纯新增 |
| 3.2 | 集成 TabManager 到 `CDPBrowserAutomation.connect()` | 修改 cdp_browser |
| 3.3 | 创建 `impl/platforms/fb/` 目录和实现 | 纯新增 |
| 3.4 | 在 `registry.py` 中注册 `messenger` 平台 | 修改 registry |
| 3.5 | 配置 `ENABLED_PLATFORMS=ig,fb` | 修改 .env |
| 3.6 | TG 通知中增加平台标签 `[IG]` / `[FB]` | 修改 tg_bot_impl |

**验证**：IG + FB 双平台并行轮询，互不干扰。

**风险**：

| 风险 | 缓解 |
|------|------|
| 两平台共用 Chrome，Cookie 隔离问题 | Meta 系列使用同一登录态，实际无冲突；非 Meta 平台需验证 |
| CDP 并发竞争 | 每平台独立 Tab + 独立锁，已在架构中解决 |

---

### 阶段 4：清理

| 步骤 | 动作 |
|------|------|
| 4.1 | 删除旧模块级函数（`ig_monitor.py`, `ig_sender.py` 等顶层文件） |
| 4.2 | `impl/` 中的类成为逻辑唯一所有者 |
| 4.3 | 移除 `contacts_db_impl.py` 中对旧 `contacts_db.py` 的委托，直接实现 |

---

### 迁移时间线估算

| 阶段 | 预计工时 | 可回退性 |
|------|---------|---------|
| 阶段 0 | 1 天 | 完全可回退（删除新文件即可） |
| 阶段 1 | 2-3 天 | 完全可回退（删除 impl/ 即可） |
| 阶段 1.5 | 1-2 天 | 测试代码，无生产影响 |
| 阶段 2 | 1-2 天 | 可回退到旧 orchestrator |
| 阶段 3 | 2-3 天（每新平台） | 可通过 ENABLED_PLATFORMS 关闭 |
| 阶段 4 | 0.5 天 | 不可回退（但此时已充分验证） |

---

## 12. 平台可行性评估

| 平台 | CDP 可行性 | 代码复用度 | 优先级 | 技术说明 |
|------|-----------|-----------|--------|---------|
| **Instagram** | 4/5 | 100% | 已实现 | 当前主平台，所有 JS 脚本已验证 |
| **Messenger** | 4/5 | 90%+ | 最高 | 同 Meta 技术栈，DOM 结构极相似；共用 Chrome 登录态；`CDPBasedMonitor` 子类只需覆盖 `scrape_js()` 和 `inbox_url` |
| **WhatsApp Web** | 4/5 | 70% | 中 | CDP 直接操控 Web 版可行，但推荐先评估 `whatsapp-web.js` 库（更稳定的非 CDP 方案）；如用 CDP 则 `CDPBasedMonitor` 可复用 |
| **Twitter/X DMs** | 3/5 | 60% | 低 | DM 页面 DOM 变化频繁，反自动化检测较强；CDP 可行但维护成本高 |
| **Discord** | 2/5 | 40% | 低 | 有官方 Bot API，建议走 API 而非 CDP；实现 `PlatformMonitor` / `PlatformSender` 但不继承 `CDPBased*` |
| **LINE** | 1/5 | - | 不推荐 | 网页版即将停服 |
| **微信** | 0/5 | - | 不可行 | 网页版已被封禁 |

### Messenger 实现预估

```python
# impl/platforms/fb/monitor.py
class FBMonitor(CDPBasedMonitor):
    @property
    def platform_id(self) -> str:
        return "messenger"

    @property
    def inbox_url(self) -> str:
        return "https://www.messenger.com/"

    def scrape_js(self) -> str:
        return _FB_SCRAPE_JS  # 与 IG 类似，仅选择器不同

    async def _scroll_inbox(self, conn) -> bool:
        # Messenger 侧边栏滚动逻辑
        ...

    def _load_last_state(self) -> dict:
        # 读取 state/fb_last_state.json
        ...

    def _save_state(self, conversations) -> None:
        # 写入 state/fb_last_state.json
        ...
```

预计 Messenger 平台从零到可用：**2-3 天**（主要时间花在调试 JS 选择器）。

---

## 附录 A：冲突消解清单

| # | 冲突点 | INTERFACE_DESIGN | MULTIPLATFORM | 合并决策 |
|---|--------|-----------------|---------------|---------|
| 1 | 抽象模式 | 纯 ABC（只定义签名） | 模板方法（基类含公共逻辑） | **纯 ABC 为顶层**；CDP 模板方法作为中间层 `cdp_base.py`，不污染 ABC |
| 2 | ws 参数 | 封装在实现内部 | 在抽象层暴露 ws | **封装在内部**（ABC 签名不含 ws） |
| 3 | 浏览器抽象 | 有 BrowserAutomation ABC | 直接调用 cdp_core | **保留 BrowserAutomation ABC**；cdp_core 成为其实现 |
| 4 | DI 方式 | 构造函数注入 | Registry 工厂 | **两者结合**：Registry 发现类 -> 工厂实例化 -> 构造函数注入编排器 |
| 5 | ABC 覆盖范围 | 8 个 ABC | 仅 Monitor + Sender | **8 个 ABC 全部保留** |
| 6 | contacts_db 主键 | username | 复合键 ig:username | **username 不变 + platform 查询参数**（低风险） |
| 7 | Tab 管理 | 未涉及 | 有 TabManager | **采纳 TabManager**，集成到 BrowserAutomation 内部 |
| 8 | 并发调度 | 未涉及 | 每平台独立锁 + 错位启动 | **采纳**，通过 `acquire_lock(lock_id)` 实现 |
| 9 | 数据模型 frozen 问题 | list/dict 在 frozen dataclass 中 | 非 frozen dataclass | **修复为 tuple**，保持 frozen |
| 10 | NewMessage 缺少 thread_id | 无 | 有 thread_id | **增加 thread_id + platform 字段** |

---

## 附录 B：测试策略

有了 ABC 接口，每个组件可独立测试：

```python
# tests/mocks.py

class MockContactStore(ContactStore):
    def __init__(self):
        self._contacts: dict[str, Contact] = {}
        self._messages: dict[str, list[Message]] = {}

    def add_contact(self, username, display_name=None, platform="instagram", **kwargs):
        c = Contact(username=username, display_name=display_name or username, platform=platform)
        self._contacts[f"{username}__{platform}"] = c
        return c

    def get_contact(self, username, platform="instagram"):
        return self._contacts.get(f"{username}__{platform}")
    # ...


class MockNotificationChannel(NotificationChannel):
    def __init__(self):
        self.notifications: list[NotificationEvent] = []
        self._queue: asyncio.Queue[UserAction] = asyncio.Queue()

    async def notify(self, event):
        self.notifications.append(event)

    async def get_pending_action(self, timeout=1.0):
        try:
            return await asyncio.wait_for(self._queue.get(), timeout=timeout)
        except asyncio.TimeoutError:
            return None
    # ...


# tests/test_orchestrator.py

async def test_poll_detects_new_message():
    monitor = MockMonitor(fake_messages=[...])
    notifier = MockNotificationChannel()
    orch = Orchestrator(
        monitors={"instagram": monitor},
        senders={...},
        notifier=notifier,
        ...
    )
    await orch.poll_once("instagram")
    assert len(notifier.notifications) == 1
    assert notifier.notifications[0].event_type == "new_message"
```
