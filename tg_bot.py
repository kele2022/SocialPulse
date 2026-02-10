#!/usr/bin/env python3
"""Telegram 机器人模块 - 接收通知、交互回复"""

import asyncio
import collections
import json
import logging
import uuid

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes
)
from config import CONFIG
import contacts_db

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
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    return app
