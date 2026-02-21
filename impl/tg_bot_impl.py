"""impl/tg_bot_impl.py -- TelegramChannel: Telegram 通知渠道实现。

内联了原 tg_bot.py 的全部逻辑，通过 ContactStore / RelationshipTracker ABC 接口
替代对 contacts_db / relationship 模块的直接调用。
"""

from __future__ import annotations

import asyncio
import collections
import json
import logging
import uuid
from datetime import datetime

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes,
)

from config import CONFIG
from interfaces import ContactStore, NotificationChannel, RelationshipTracker
from models import NotificationEvent, UserAction

logger = logging.getLogger(__name__)

# 平台标签映射
_PLATFORM_TAGS: dict[str, str] = {
    "instagram": "[IG]",
    "messenger": "[FB]",
    "tiktok": "[TK]",
}

# callback_data 使用 UUID 映射表
_callback_map = collections.OrderedDict()
_MAX_CALLBACK_MAP_SIZE = 500
_pending_custom_reply = {}  # {chat_id: contact_name}

# 回复请求队列，由 orchestrator 统一消费
reply_queue = asyncio.Queue()


def _escape_md(text: str) -> str:
    for ch in ('\\', '`', '*', '_', '{', '}', '[', ']', '(', ')', '#', '+', '-', '.', '!', '|'):
        text = text.replace(ch, f'\\{ch}')
    return text


def _platform_tag(contact) -> str:
    platform = ""
    if contact and hasattr(contact, "platform"):
        platform = contact.platform if isinstance(contact.platform, str) else ""
    return _PLATFORM_TAGS.get(platform, "")


def _auth_check(update: Update) -> bool:
    return str(update.effective_chat.id) == CONFIG["tg_chat_id"]


def _make_callback_id(data: dict) -> str:
    cid = str(uuid.uuid4())[:8]
    _callback_map[cid] = data
    while len(_callback_map) > _MAX_CALLBACK_MAP_SIZE:
        _callback_map.popitem(last=False)
    return cid


class TelegramChannel(NotificationChannel):
    """Telegram 通知渠道，内置所有命令处理逻辑。"""

    def __init__(
        self,
        contacts: ContactStore | None = None,
        relationships: RelationshipTracker | None = None,
    ):
        self._app = None
        self._contacts = contacts
        self._relationships = relationships

    async def notify(self, event: NotificationEvent) -> None:
        if self._app is None:
            logger.warning("TelegramChannel not started, cannot notify")
            return

        tag = _platform_tag(event.contact)

        if event.event_type == "new_message":
            display_name = f"{tag} {event.contact_name}" if tag else event.contact_name
            await _notify_new_message(
                self._app,
                display_name,
                event.message,
                suggestions=list(event.suggestions) if event.suggestions else None,
            )
        elif event.event_type == "proactive_reminder":
            contact_dict = _contact_to_dict(event.contact) if event.contact else {
                "display_name": event.contact_name,
            }
            if tag and "display_name" in contact_dict:
                contact_dict["display_name"] = f"{tag} {contact_dict['display_name']}"
            await _notify_proactive_reminder(
                self._app,
                contact_dict,
                list(event.openers) if event.openers else [],
                self._relationships,
                self._contacts,
            )
        elif event.event_type == "system":
            await self._app.bot.send_message(
                chat_id=CONFIG["tg_chat_id"],
                text=event.message,
            )

    async def get_pending_action(self, timeout: float = 1.0) -> UserAction | None:
        try:
            request = await asyncio.wait_for(reply_queue.get(), timeout=timeout)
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
        self._app = _create_app(self._contacts, self._relationships)
        await self._app.initialize()
        await self._app.start()
        await self._app.bot.delete_webhook(drop_pending_updates=True)
        await self._app.updater.start_polling(drop_pending_updates=True)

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


# ── 通知函数 ──

async def _notify_new_message(app, contact_name, message, suggestions=None):
    safe_name = _escape_md(contact_name)
    safe_msg = _escape_md(message)
    text = f"\U0001f4e8 *IG 新消息*\n来自: *{safe_name}*\n内容: {safe_msg}\n"

    buttons = []
    if suggestions:
        text += "\n\U0001f4a1 *AI 建议:*\n"
        for i, s in enumerate(suggestions, 1):
            text += f"{i}. {_escape_md(s)}\n"
            cid = _make_callback_id({"action": "reply", "contact": contact_name, "message": s})
            buttons.append(InlineKeyboardButton(f"\u2709\ufe0f {s[:12]}", callback_data=cid))

    custom_cid = _make_callback_id({"action": "custom", "contact": contact_name})
    buttons.append(InlineKeyboardButton("\u270d\ufe0f 自定义回复", callback_data=custom_cid))

    keyboard = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]

    await app.bot.send_message(
        chat_id=CONFIG["tg_chat_id"],
        text=text,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def _notify_proactive_reminder(
    app, contact: dict, openers: list[str],
    relationships: RelationshipTracker | None = None,
    contacts: ContactStore | None = None,
):
    contact_name = contact.get("display_name", contact.get("ig_username", "?"))
    stage = contact.get("relationship_stage", "new")

    stage_info = None
    if relationships:
        stage_info = relationships.get_stage_info(stage)
    stage_label = stage_info.label if stage_info else stage
    stage_emoji = stage_info.emoji if stage_info else ""

    last_chat_ago = "未知"
    if relationships and hasattr(contact, "last_chat_at"):
        # Contact dataclass
        from models import Contact
        if isinstance(contact, Contact):
            last_chat_ago = relationships.format_last_chat_ago(contact)
    else:
        # dict
        last_chat = contact.get("last_chat_at", "")
        if last_chat:
            try:
                delta = datetime.now() - datetime.fromisoformat(last_chat)
                hours = delta.total_seconds() / 3600
                if hours < 1:
                    last_chat_ago = "刚刚"
                elif hours < 24:
                    last_chat_ago = f"{int(hours)}小时前"
                else:
                    last_chat_ago = f"{int(hours / 24)}天前"
            except (ValueError, TypeError):
                pass
        else:
            last_chat_ago = "从未聊过"

    # 上次聊天摘要
    last_chat_summary = "暂无聊天记录"
    if contacts:
        msgs = contacts.get_messages(contact_name, limit=3)
        if msgs:
            content = msgs[-1].content
            if len(content) > 40:
                content = content[:40] + "..."
            last_chat_summary = f'"{content}"'

    text = (
        f"\U0001f48c 是时候联系 {contact_name} 了\n\n"
        f"\U0001f4ca {stage_emoji}{stage_label} | 上次聊天: {last_chat_ago}\n"
        f"\U0001f4ac 上次聊了: {last_chat_summary}\n\n"
    )

    keyboard = []

    if openers:
        text += "\U0001f3af 开场建议:\n"
        send_row = []
        for i, opener in enumerate(openers, 1):
            text += f"{i}. {opener}\n"
            cid = _make_callback_id({
                "action": "proactive_send",
                "contact": contact_name,
                "message": opener,
            })
            send_row.append(InlineKeyboardButton(f"{i}\ufe0f\u20e3 发送", callback_data=cid))
        keyboard.append(send_row)

    custom_cid = _make_callback_id({"action": "custom", "contact": contact_name})
    refresh_cid = _make_callback_id({
        "action": "proactive_refresh",
        "contact": contact_name,
        "stage": stage,
    })
    keyboard.append([
        InlineKeyboardButton("\u270d\ufe0f 自己写", callback_data=custom_cid),
        InlineKeyboardButton("\U0001f504 换一组", callback_data=refresh_cid),
    ])

    later_cid = _make_callback_id({"action": "proactive_later", "contact": contact_name})
    skip_cid = _make_callback_id({"action": "proactive_skip", "contact": contact_name})
    keyboard.append([
        InlineKeyboardButton("\u23f0 2h后提醒", callback_data=later_cid),
        InlineKeyboardButton("\u23ed\ufe0f 跳过", callback_data=skip_cid),
    ])

    await app.bot.send_message(
        chat_id=CONFIG["tg_chat_id"],
        text=text,
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


# ── 命令和回调处理 ──

def _create_app(
    contacts: ContactStore | None = None,
    relationships: RelationshipTracker | None = None,
) -> Application:
    """创建并配置 Telegram Bot Application。"""
    app = Application.builder().token(CONFIG["tg_bot_token"]).build()

    # 存储 ABC 依赖到 bot_data，供 handler 使用
    app.bot_data["contacts"] = contacts
    app.bot_data["relationships"] = relationships

    app.add_handler(CommandHandler("status", _cmd_status))
    app.add_handler(CommandHandler("contacts", _cmd_contacts))
    app.add_handler(CommandHandler("reply", _cmd_reply))
    app.add_handler(CommandHandler("mark", _cmd_mark))
    app.add_handler(CommandHandler("stage", _cmd_stage))
    app.add_handler(CommandHandler("relationship", _cmd_relationship))
    app.add_handler(CallbackQueryHandler(_handle_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, _handle_text))
    return app


async def _cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _auth_check(update):
        return
    contacts: ContactStore = context.application.bot_data.get("contacts")
    if not contacts:
        await update.message.reply_text("ContactStore 未初始化")
        return
    stats = contacts.get_stats()
    categories_str = _escape_md(json.dumps(stats['categories'], ensure_ascii=False))
    text = (
        f"\U0001f4ca *Bot 状态*\n"
        f"联系人: {stats['total_contacts']}\n"
        f"消息总数: {stats['total_messages']}\n"
        f"分类: {categories_str}"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


async def _cmd_contacts(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _auth_check(update):
        return
    contacts: ContactStore = context.application.bot_data.get("contacts")
    if not contacts:
        return
    contact_list = contacts.list_contacts()
    if not contact_list:
        await update.message.reply_text("暂无联系人")
        return
    lines = []
    for c in contact_list[:20]:
        lines.append(f"- {c.display_name} [{c.category}] msgs:{c.message_count}")
    await update.message.reply_text("\n".join(lines))


async def _cmd_reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _auth_check(update):
        return
    args = context.args
    if len(args) < 2:
        await update.message.reply_text("用法: /reply <联系人名> <消息内容>")
        return
    contact = args[0]
    message = " ".join(args[1:])
    await update.message.reply_text(f"\u23f3 正在发送给 {contact}...")
    await reply_queue.put({
        "contact": contact,
        "message": message,
        "chat_id": update.effective_chat.id,
    })


async def _cmd_mark(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _auth_check(update):
        return
    contacts: ContactStore = context.application.bot_data.get("contacts")
    relationships: RelationshipTracker = context.application.bot_data.get("relationships")
    if not contacts:
        return

    args = context.args
    if len(args) < 2:
        await update.message.reply_text(
            "用法: /mark <联系人名> <interested|hot|none>\n示例: /mark John hot"
        )
        return
    contact_name = args[0]
    level = args[1].lower()
    if level not in ("interested", "hot", "none"):
        await update.message.reply_text("兴趣等级必须是: interested / hot / none")
        return
    if not contacts.contact_exists(contact_name):
        await update.message.reply_text(f"联系人 '{contact_name}' 不存在")
        return

    contacts.update_contact(contact_name, interest_level=level)
    c = contacts.get_contact(contact_name)
    stage_str = c.relationship_stage if c else "new"

    stage_label = stage_str
    stage_emoji_str = ""
    if relationships:
        si = relationships.get_stage_info(stage_str if isinstance(stage_str, str) else "new")
        stage_label = si.label
        stage_emoji_str = si.emoji

    emoji = {"none": "\u26aa", "interested": "\U0001f49b", "hot": "\u2764\ufe0f"}.get(level, "\u26aa")
    await update.message.reply_text(
        f"{emoji} 已标记 {contact_name} 兴趣等级为 {level}\n"
        f"当前阶段: {stage_emoji_str}{stage_label}"
    )


async def _cmd_stage(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _auth_check(update):
        return
    contacts: ContactStore = context.application.bot_data.get("contacts")
    relationships: RelationshipTracker = context.application.bot_data.get("relationships")
    if not contacts:
        return

    args = context.args
    if len(args) < 2:
        await update.message.reply_text(
            "用法: /stage <联系人名> <new|flirting|dating>\n示例: /stage John flirting"
        )
        return
    contact_name = args[0]
    stage = args[1].lower()
    if stage not in ("new", "flirting", "dating"):
        await update.message.reply_text("关系阶段必须是: new / flirting / dating")
        return
    if not contacts.contact_exists(contact_name):
        await update.message.reply_text(f"联系人 '{contact_name}' 不存在")
        return

    interval_h = 72
    stage_label = stage
    stage_emoji_str = ""
    if relationships:
        si = relationships.get_stage_info(stage)
        interval_h = si.interval_h
        stage_label = si.label
        stage_emoji_str = si.emoji

    contacts.update_contact(
        contact_name,
        relationship_stage=stage,
        proactive_interval_hours=interval_h,
    )
    await update.message.reply_text(
        f"{stage_emoji_str} 已设置 {contact_name} 关系阶段为 {stage_label}\n"
        f"联系间隔: {interval_h}小时"
    )


async def _cmd_relationship(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _auth_check(update):
        return
    contacts: ContactStore = context.application.bot_data.get("contacts")
    relationships: RelationshipTracker = context.application.bot_data.get("relationships")
    if not contacts:
        return

    args = context.args

    if args:
        contact_name = args[0]
        c = contacts.get_contact(contact_name)
        if not c:
            await update.message.reply_text(f"联系人 '{contact_name}' 不存在")
            return

        stage_str = c.relationship_stage if isinstance(c.relationship_stage, str) else "new"
        interest = c.interest_level if isinstance(c.interest_level, str) else "none"
        interest_emoji = {"none": "\u26aa", "interested": "\U0001f49b", "hot": "\u2764\ufe0f"}.get(interest, "\u26aa")

        stage_label = stage_str
        stage_emoji_str = ""
        last_chat_ago = "未知"
        if relationships:
            si = relationships.get_stage_info(stage_str)
            stage_label = si.label
            stage_emoji_str = si.emoji
            last_chat_ago = relationships.format_last_chat_ago(c)

        text = (
            f"\U0001f4cb *{_escape_md(contact_name)}* 关系面板\n\n"
            f"阶段: {stage_emoji_str}{stage_label}\n"
            f"兴趣: {interest_emoji} {interest}\n"
            f"上次聊天: {last_chat_ago}\n"
            f"联系间隔: {c.proactive_interval_hours}小时\n"
            f"平台: {c.platform}"
        )
        await update.message.reply_text(text, parse_mode="Markdown")
    else:
        contact_list = contacts.list_contacts()
        if not contact_list:
            await update.message.reply_text("暂无联系人")
            return

        hot = [c for c in contact_list if (c.interest_level if isinstance(c.interest_level, str) else "none") == "hot"]
        interested = [c for c in contact_list if (c.interest_level if isinstance(c.interest_level, str) else "none") == "interested"]
        none_list = [c for c in contact_list if (c.interest_level if isinstance(c.interest_level, str) else "none") == "none"]

        lines = ["\U0001f4cb *关系管理面板*\n"]

        def _format(c):
            name = c.display_name or c.username
            s = c.relationship_stage if isinstance(c.relationship_stage, str) else "new"
            s_label = s
            s_emoji = ""
            lca = "未知"
            if relationships:
                si = relationships.get_stage_info(s)
                s_label = si.label
                s_emoji = si.emoji
                lca = relationships.format_last_chat_ago(c)
            return f"{s_emoji} {_escape_md(name)} \\| {s_label} \\| {lca}"

        if hot:
            lines.append("\u2764\ufe0f *重点关注*")
            for c in hot:
                lines.append(_format(c))
            lines.append("")
        if interested:
            lines.append("\U0001f49b *感兴趣*")
            for c in interested:
                lines.append(_format(c))
            lines.append("")
        if none_list:
            lines.append("\u26aa *未标记*")
            for c in none_list:
                lines.append(_format(c))

        await update.message.reply_text("\n".join(lines), parse_mode="MarkdownV2")


async def _handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _auth_check(update):
        await update.callback_query.answer("未授权")
        return

    query = update.callback_query
    await query.answer()

    data = _callback_map.get(query.data)
    if not data:
        await query.edit_message_text("\u26a0\ufe0f 按钮已过期，请重新操作")
        return

    contacts: ContactStore = context.application.bot_data.get("contacts")

    if data["action"] == "reply":
        await query.edit_message_text(f"\u23f3 正在发送给 {data['contact']}...")
        await reply_queue.put({
            "contact": data["contact"],
            "message": data["message"],
            "message_id": query.message.message_id,
            "chat_id": query.message.chat_id,
        })
    elif data["action"] == "custom":
        _pending_custom_reply[str(query.message.chat_id)] = data["contact"]
        await query.edit_message_text(
            f"\u270d\ufe0f 请输入给 *{_escape_md(data['contact'])}* 的回复，下一条消息将发送给 TA",
            parse_mode="Markdown",
        )
    elif data["action"] == "proactive_send":
        await query.edit_message_text(f"\u23f3 正在发送给 {data['contact']}...")
        await reply_queue.put({
            "contact": data["contact"],
            "message": data["message"],
            "message_id": query.message.message_id,
            "chat_id": query.message.chat_id,
        })
        if contacts:
            contacts.update_contact(
                data["contact"],
                last_proactive_at=datetime.now().isoformat(),
            )
    elif data["action"] == "proactive_refresh":
        # 换一组 — 提示用户，实际重新生成由 orchestrator 处理
        await query.edit_message_text(f"\U0001f504 请稍后，正在重新生成 {data['contact']} 的开场白...")
    elif data["action"] == "proactive_later":
        if contacts:
            contacts.update_contact(
                data["contact"],
                last_reminded_at=datetime.now().isoformat(),
            )
        await query.edit_message_text(f"\u23f0 好的，2小时后再提醒你联系 {data['contact']}")
    elif data["action"] == "proactive_skip":
        if contacts:
            contacts.update_contact(
                data["contact"],
                last_proactive_at=datetime.now().isoformat(),
            )
        await query.edit_message_text(f"\u23ed\ufe0f 已跳过 {data['contact']}，下个周期再提醒")


async def _handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _auth_check(update):
        return
    chat_id = str(update.effective_chat.id)
    if chat_id in _pending_custom_reply:
        contact = _pending_custom_reply.pop(chat_id)
        message = update.message.text
        await update.message.reply_text(f"\u23f3 正在发送给 {contact}...")
        await reply_queue.put({
            "contact": contact,
            "message": message,
            "chat_id": update.effective_chat.id,
        })


def _contact_to_dict(contact) -> dict:
    """将 Contact dataclass 转为 dict。"""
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
