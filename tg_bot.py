#!/usr/bin/env python3
"""Telegram 机器人模块 - 接收通知、交互回复"""

import asyncio
import collections
import json
import logging
import uuid
from datetime import datetime

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes
)
from config import CONFIG
import contacts_db
import relationship

logger = logging.getLogger(__name__)

# callback_data 使用 UUID 映射表，避免数据过长或被篡改
_callback_map = collections.OrderedDict()  # {uuid_str: {"action": "reply", "contact": "...", "message": "..."}}
_MAX_CALLBACK_MAP_SIZE = 500  # 映射表最大条目数，超出时淘汰最旧条目
_pending_custom_reply = {}  # {chat_id: contact_name} 用于自定义回复状态

# 回复请求队列，由 orchestrator 统一消费
reply_queue = asyncio.Queue()


def _escape_md(text: str) -> str:
    """转义 Telegram Markdown 特殊字符"""
    for ch in ('\\', '`', '*', '_', '{', '}', '[', ']', '(', ')', '#', '+', '-', '.', '!', '|'):
        text = text.replace(ch, f'\\{ch}')
    return text


def _auth_check(update: Update) -> bool:
    """统一鉴权检查：只允许配置的 chat_id"""
    chat_id = str(update.effective_chat.id)
    return chat_id == CONFIG["tg_chat_id"]


def _make_callback_id(data: dict) -> str:
    """生成 UUID callback_data，存入映射表"""
    cid = str(uuid.uuid4())[:8]
    _callback_map[cid] = data
    # 淘汰最旧条目，防止内存无限增长
    while len(_callback_map) > _MAX_CALLBACK_MAP_SIZE:
        _callback_map.popitem(last=False)
    return cid


async def notify_new_message(app, contact_name, message, suggestions=None):
    """发送新消息通知到 Telegram

    包含联系人名、消息内容、AI 建议按钮和自定义回复按钮。
    """
    safe_name = _escape_md(contact_name)
    safe_msg = _escape_md(message)
    text = f"📨 *IG 新消息*\n来自: *{safe_name}*\n内容: {safe_msg}\n"

    buttons = []
    if suggestions:
        text += "\n💡 *AI 建议:*\n"
        for i, s in enumerate(suggestions, 1):
            text += f"{i}. {_escape_md(s)}\n"
            cid = _make_callback_id({"action": "reply", "contact": contact_name, "message": s})
            buttons.append(InlineKeyboardButton(f"✉️ {s[:12]}", callback_data=cid))

    # 自定义回复按钮
    custom_cid = _make_callback_id({"action": "custom", "contact": contact_name})
    buttons.append(InlineKeyboardButton("✍️ 自定义回复", callback_data=custom_cid))

    # 每行 2 个按钮
    keyboard = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]

    await app.bot.send_message(
        chat_id=CONFIG["tg_chat_id"],
        text=text,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /status 命令"""
    if not _auth_check(update):
        return
    stats = contacts_db.get_stats()
    categories_str = _escape_md(json.dumps(stats['categories'], ensure_ascii=False))
    text = (f"📊 *Bot 状态*\n"
            f"联系人: {stats['total_contacts']}\n"
            f"消息总数: {stats['total_messages']}\n"
            f"分类: {categories_str}")
    await update.message.reply_text(text, parse_mode="Markdown")


async def cmd_contacts(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /contacts 命令"""
    if not _auth_check(update):
        return
    contacts = contacts_db.list_contacts()
    if not contacts:
        await update.message.reply_text("暂无联系人")
        return
    lines = []
    for c in contacts[:20]:
        lines.append(f"- {c['display_name']} [{c['category']}] msgs:{c['message_count']}")
    await update.message.reply_text("\n".join(lines))


async def cmd_reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /reply <联系人> <消息> 命令"""
    if not _auth_check(update):
        return
    args = context.args
    if len(args) < 2:
        await update.message.reply_text("用法: /reply <联系人名> <消息内容>")
        return
    contact = args[0]
    message = " ".join(args[1:])
    await update.message.reply_text(f"⏳ 正在发送给 {contact}...")
    await reply_queue.put({
        "contact": contact,
        "message": message,
        "chat_id": update.effective_chat.id
    })


async def cmd_mark(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /mark <联系人> <interested|hot|none> 命令 - 标记兴趣等级"""
    if not _auth_check(update):
        return
    args = context.args
    if len(args) < 2:
        await update.message.reply_text(
            "用法: /mark <联系人名> <interested|hot|none>\n"
            "示例: /mark John hot"
        )
        return
    contact_name = args[0]
    level = args[1].lower()
    if level not in ("interested", "hot", "none"):
        await update.message.reply_text("兴趣等级必须是: interested / hot / none")
        return
    if not contacts_db.contact_exists(contact_name):
        await update.message.reply_text(f"联系人 '{contact_name}' 不存在")
        return
    contacts_db.update_contact(contact_name, interest_level=level)
    stage_info = relationship.get_stage_info(
        contacts_db.get_contact(contact_name).get("relationship_stage", "new")
    )
    emoji = {"none": "⚪", "interested": "💛", "hot": "❤️"}.get(level, "⚪")
    await update.message.reply_text(
        f"{emoji} 已标记 {contact_name} 兴趣等级为 {level}\n"
        f"当前阶段: {stage_info['emoji']}{stage_info['label']}"
    )


async def cmd_stage(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /stage <联系人> <new|flirting|dating> 命令 - 设置关系阶段"""
    if not _auth_check(update):
        return
    args = context.args
    if len(args) < 2:
        await update.message.reply_text(
            "用法: /stage <联系人名> <new|flirting|dating>\n"
            "示例: /stage John flirting"
        )
        return
    contact_name = args[0]
    stage = args[1].lower()
    if stage not in ("new", "flirting", "dating"):
        await update.message.reply_text("关系阶段必须是: new / flirting / dating")
        return
    if not contacts_db.contact_exists(contact_name):
        await update.message.reply_text(f"联系人 '{contact_name}' 不存在")
        return
    # 更新阶段并同步默认联系间隔
    stage_info = relationship.get_stage_info(stage)
    contacts_db.update_contact(
        contact_name,
        relationship_stage=stage,
        proactive_interval_hours=stage_info["interval_h"],
    )
    await update.message.reply_text(
        f"{stage_info['emoji']} 已设置 {contact_name} 关系阶段为 {stage_info['label']}\n"
        f"联系间隔: {stage_info['interval_h']}小时"
    )


async def cmd_relationship(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理 /relationship [联系人] 命令 - 查看关系状态面板"""
    if not _auth_check(update):
        return
    args = context.args

    if args:
        # 查看单个联系人
        contact_name = args[0]
        contact = contacts_db.get_contact(contact_name)
        if not contact:
            await update.message.reply_text(f"联系人 '{contact_name}' 不存在")
            return
        stage = contact.get("relationship_stage", "new")
        stage_info = relationship.get_stage_info(stage)
        interest = contact.get("interest_level", "none")
        interest_emoji = {"none": "⚪", "interested": "💛", "hot": "❤️"}.get(interest, "⚪")
        last_chat_ago = relationship.format_last_chat_ago(contact)
        interval = contact.get("proactive_interval_hours", 72)

        text = (
            f"📋 *{_escape_md(contact_name)}* 关系面板\n\n"
            f"阶段: {stage_info['emoji']}{stage_info['label']}\n"
            f"兴趣: {interest_emoji} {interest}\n"
            f"上次聊天: {last_chat_ago}\n"
            f"联系间隔: {interval}小时\n"
            f"平台: {contact.get('platform', 'instagram')}"
        )
        await update.message.reply_text(text, parse_mode="Markdown")
    else:
        # 列出所有联系人，按兴趣分组
        contacts = contacts_db.list_contacts()
        if not contacts:
            await update.message.reply_text("暂无联系人")
            return

        hot = [c for c in contacts if c.get("interest_level") == "hot"]
        interested = [c for c in contacts if c.get("interest_level") == "interested"]
        none_list = [c for c in contacts if c.get("interest_level", "none") == "none"]

        lines = ["📋 *关系管理面板*\n"]

        def _format_contact(c):
            name = c.get("display_name", c.get("ig_username", "?"))
            stage = c.get("relationship_stage", "new")
            stage_info = relationship.get_stage_info(stage)
            last_chat_ago = relationship.format_last_chat_ago(c)
            return f"{stage_info['emoji']} {_escape_md(name)} \\| {stage_info['label']} \\| {last_chat_ago}"

        if hot:
            lines.append("❤️ *重点关注*")
            for c in hot:
                lines.append(_format_contact(c))
            lines.append("")

        if interested:
            lines.append("💛 *感兴趣*")
            for c in interested:
                lines.append(_format_contact(c))
            lines.append("")

        if none_list:
            lines.append("⚪ *未标记*")
            for c in none_list:
                lines.append(_format_contact(c))

        await update.message.reply_text("\n".join(lines), parse_mode="MarkdownV2")


async def notify_proactive_reminder(app, contact: dict, openers: list[str]):
    """发送主动联系提醒到 Telegram（供 orchestrator.relationship_loop 调用）

    显示开场白建议 + 上次对话摘要 + 操作按钮
    """
    contact_name = contact.get("display_name", contact.get("ig_username", "?"))
    stage = contact.get("relationship_stage", "new")
    stage_info = relationship.get_stage_info(stage)
    last_chat_ago = relationship.format_last_chat_ago(contact)
    last_chat_summary = relationship.get_last_chat_summary(contact_name)

    text = (
        f"\U0001f48c 是时候联系 {contact_name} 了\n\n"
        f"\U0001f4ca {stage_info['emoji']}{stage_info['label']} | 上次聊天: {last_chat_ago}\n"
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

    # 自定义回复 + 换一组
    custom_cid = _make_callback_id({
        "action": "custom",
        "contact": contact_name,
    })
    refresh_cid = _make_callback_id({
        "action": "proactive_refresh",
        "contact": contact_name,
        "stage": stage,
    })
    keyboard.append([
        InlineKeyboardButton("\u270d\ufe0f 自己写", callback_data=custom_cid),
        InlineKeyboardButton("\U0001f504 换一组", callback_data=refresh_cid),
    ])

    # 稍后提醒 + 跳过
    later_cid = _make_callback_id({
        "action": "proactive_later",
        "contact": contact_name,
    })
    skip_cid = _make_callback_id({
        "action": "proactive_skip",
        "contact": contact_name,
    })
    keyboard.append([
        InlineKeyboardButton("\u23f0 2h后提醒", callback_data=later_cid),
        InlineKeyboardButton("\u23ed\ufe0f 跳过", callback_data=skip_cid),
    ])

    await app.bot.send_message(
        chat_id=CONFIG["tg_chat_id"],
        text=text,
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理按钮回调"""
    if not _auth_check(update):
        await update.callback_query.answer("未授权")
        return

    query = update.callback_query
    await query.answer()

    data = _callback_map.get(query.data)
    if not data:
        await query.edit_message_text("⚠️ 按钮已过期，请重新操作")
        return

    if data["action"] == "reply":
        await query.edit_message_text(f"⏳ 正在发送给 {data['contact']}...")
        await reply_queue.put({
            "contact": data["contact"],
            "message": data["message"],
            "message_id": query.message.message_id,
            "chat_id": query.message.chat_id
        })
    elif data["action"] == "custom":
        _pending_custom_reply[str(query.message.chat_id)] = data["contact"]
        await query.edit_message_text(
            f"✍️ 请输入给 *{_escape_md(data['contact'])}* 的回复，下一条消息将发送给 TA",
            parse_mode="Markdown"
        )
    elif data["action"] == "proactive_send":
        # 主动开场白 - 发送选中的建议，走 reply_queue
        await query.edit_message_text(f"⏳ 正在发送给 {data['contact']}...")
        await reply_queue.put({
            "contact": data["contact"],
            "message": data["message"],
            "message_id": query.message.message_id,
            "chat_id": query.message.chat_id,
        })
        # 更新 last_proactive_at
        contacts_db.update_contact(
            data["contact"],
            last_proactive_at=datetime.now().isoformat(),
        )
    elif data["action"] == "proactive_refresh":
        # 换一组 - 重新生成开场白建议
        contact_name = data["contact"]
        stage = data.get("stage", "new")
        await query.edit_message_text(f"🔄 正在重新生成 {contact_name} 的开场白...")
        history = contacts_db.get_messages(contact_name, limit=10)
        openers = await relationship.generate_proactive_opener(contact_name, stage, history)
        if openers:
            contact = contacts_db.get_contact(contact_name)
            if contact:
                await notify_proactive_reminder(
                    context.application, contact, openers
                )
        else:
            await context.application.bot.send_message(
                chat_id=query.message.chat_id,
                text=f"⚠️ 生成开场白失败，请稍后再试",
            )
    elif data["action"] == "proactive_later":
        # 2小时后提醒 - 更新 last_reminded_at 使其延后触发
        contacts_db.update_contact(
            data["contact"],
            last_reminded_at=datetime.now().isoformat(),
        )
        await query.edit_message_text(f"⏰ 好的，2小时后再提醒你联系 {data['contact']}")
    elif data["action"] == "proactive_skip":
        # 跳过 - 更新 last_proactive_at 到当前时间，本周期不再提醒
        contacts_db.update_contact(
            data["contact"],
            last_proactive_at=datetime.now().isoformat(),
        )
        await query.edit_message_text(f"⏭️ 已跳过 {data['contact']}，下个周期再提醒")


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """处理自由文本（用于自定义回复）"""
    if not _auth_check(update):
        return
    chat_id = str(update.effective_chat.id)
    if chat_id in _pending_custom_reply:
        contact = _pending_custom_reply.pop(chat_id)
        message = update.message.text
        await update.message.reply_text(f"⏳ 正在发送给 {contact}...")
        await reply_queue.put({
            "contact": contact,
            "message": message,
            "chat_id": update.effective_chat.id
        })


def create_app():
    """创建并配置 Telegram Bot Application"""
    app = Application.builder().token(CONFIG["tg_bot_token"]).build()
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("contacts", cmd_contacts))
    app.add_handler(CommandHandler("reply", cmd_reply))
    app.add_handler(CommandHandler("mark", cmd_mark))
    app.add_handler(CommandHandler("stage", cmd_stage))
    app.add_handler(CommandHandler("relationship", cmd_relationship))
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    return app
