"""impl/tg_bot_impl.py -- TelegramChannel: 封装 tg_bot.py 为 NotificationChannel ABC 实现。"""

from __future__ import annotations

import asyncio
import logging

import tg_bot as _tg
from config import CONFIG
from interfaces import NotificationChannel
from models import NotificationEvent, UserAction

logger = logging.getLogger(__name__)

# 平台标签映射
_PLATFORM_TAGS: dict[str, str] = {
    "instagram": "[IG]",
    "messenger": "[FB]",
}


def _platform_tag(contact) -> str:
    """从 Contact 或 NotificationEvent 获取平台标签。"""
    platform = ""
    if contact and hasattr(contact, "platform"):
        platform = contact.platform if isinstance(contact.platform, str) else ""
    return _PLATFORM_TAGS.get(platform, "")


class TelegramChannel(NotificationChannel):
    """Telegram 通知渠道，封装 tg_bot.py。

    支持多平台标签 [IG] / [FB]，通过 Contact.platform 自动判断。
    """

    def __init__(self):
        self._app = None

    async def notify(self, event: NotificationEvent) -> None:
        if self._app is None:
            logger.warning("TelegramChannel not started, cannot notify")
            return

        tag = _platform_tag(event.contact)

        if event.event_type == "new_message":
            # 在联系人名前加平台标签
            display_name = f"{tag} {event.contact_name}" if tag else event.contact_name
            await _tg.notify_new_message(
                self._app,
                display_name,
                event.message,
                suggestions=list(event.suggestions) if event.suggestions else None,
            )
        elif event.event_type == "proactive_reminder":
            contact_dict = _contact_to_dict(event.contact) if event.contact else {
                "display_name": event.contact_name,
            }
            # 在 display_name 前加平台标签
            if tag and "display_name" in contact_dict:
                contact_dict["display_name"] = f"{tag} {contact_dict['display_name']}"
            await _tg.notify_proactive_reminder(
                self._app,
                contact_dict,
                list(event.openers) if event.openers else [],
            )
        elif event.event_type == "system":
            await self._app.bot.send_message(
                chat_id=CONFIG["tg_chat_id"],
                text=event.message,
            )

    async def get_pending_action(self, timeout: float = 1.0) -> UserAction | None:
        try:
            request = await asyncio.wait_for(_tg.reply_queue.get(), timeout=timeout)
        except asyncio.TimeoutError:
            return None

        return UserAction(
            action="reply",
            contact=request.get("contact", ""),
            message=request.get("message", ""),
            extra=tuple(
                (k, v) for k, v in request.items()
                if k not in ("contact", "message")
            ),
        )

    async def send_system_message(self, text: str) -> None:
        if self._app is None:
            logger.warning("TelegramChannel not started, cannot send system message")
            return
        await self._app.bot.send_message(
            chat_id=CONFIG["tg_chat_id"],
            text=text,
        )

    async def start(self) -> None:
        self._app = _tg.create_app()
        await self._app.initialize()
        await self._app.start()
        await self._app.bot.delete_webhook(drop_pending_updates=True)
        await self._app.updater.start_polling(drop_pending_updates=True)

        from telegram import BotCommand
        await self._app.bot.set_my_commands([
            BotCommand("status", "查看 Bot 状态"),
            BotCommand("contacts", "查看联系人列表"),
            BotCommand("reply", "回复消息: /reply <联系人> <消息>"),
            BotCommand("mark", "标记兴趣: /mark <联系人> <interested|hot|none>"),
            BotCommand("stage", "设置阶段: /stage <联系人> <new|flirting|dating>"),
            BotCommand("relationship", "查看关系面板"),
        ])
        logger.info("TelegramChannel started")

    async def stop(self) -> None:
        if self._app is None:
            return
        await self._app.updater.stop()
        await self._app.stop()
        await self._app.shutdown()
        logger.info("TelegramChannel stopped")


def _contact_to_dict(contact) -> dict:
    """将 Contact dataclass 转为 dict（兼容旧 tg_bot API）。"""
    if contact is None:
        return {}
    return {
        "ig_username": contact.username,
        "display_name": contact.display_name,
        "nickname": contact.nickname,
        "notes": contact.notes,
        "tags": list(contact.tags),
        "category": contact.category,
        "platform": contact.platform,
        "interest_level": contact.interest_level.value if hasattr(contact.interest_level, "value") else contact.interest_level,
        "relationship_stage": contact.relationship_stage.value if hasattr(contact.relationship_stage, "value") else contact.relationship_stage,
        "proactive_interval_hours": contact.proactive_interval_hours,
        "last_chat_at": contact.last_chat_at,
        "last_proactive_at": contact.last_proactive_at,
        "last_reminded_at": contact.last_reminded_at,
        "message_count": contact.message_count,
    }
