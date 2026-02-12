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
    thread_id: str = ""
    platform: str = "instagram"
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
    new_messages: tuple[NewMessage, ...] = ()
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
    extra: tuple[tuple[str, Any], ...] = ()


@dataclass(frozen=True)
class UserAction:
    """用户操作。"""
    action: str                       # "reply" | "custom" | "skip" | "later" | "refresh"
    contact: str = ""
    message: str = ""
    extra: tuple[tuple[str, Any], ...] = ()
