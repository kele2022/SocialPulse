#!/usr/bin/env python3
"""主程序入口 - 启动 TG Bot + IG 轮询，并行运行，统一错误处理"""

import asyncio
import logging
import random
import signal
from datetime import datetime
from pathlib import Path

from config import CONFIG
import cdp_core
import ig_monitor
import ig_sender
import ai_suggest
import tg_bot
import contacts_db
import relationship
import ig_deep_sync

# 日志配置
log_dir = Path(CONFIG["log_dir"])
log_dir.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    handlers=[
        logging.FileHandler(log_dir / "ig_bot.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("orchestrator")

# 状态
_running = True
_error_count = 0


_INIT_VERSION_FILE = Path(__file__).parent / ".relationship_init_v2"


async def init_relationships(tg_app):
    """首次启动时用 AI 分析所有联系人的聊天记录，自动设置兴趣和关系阶段

    只处理 interest_level == "none" 且有聊天记录的联系人。
    使用版本文件防止每次重启重复分析。
    """
    if _INIT_VERSION_FILE.exists():
        logger.info("关系初始化已完成（版本标记存在），跳过")
        return

    contacts = contacts_db.list_contacts()
    uninitialized = [
        c for c in contacts
        if c.get("interest_level", "none") == "none" and c.get("message_count", 0) > 0
    ]

    if not uninitialized:
        _INIT_VERSION_FILE.write_text("done")
        logger.info("所有联系人关系状态已初始化，跳过")
        return

    logger.info(f"开始分析 {len(uninitialized)} 个联系人的关系状态...")
    updated = 0

    for contact in uninitialized:
        name = contact.get("display_name", contact.get("ig_username", "?"))
        history = contacts_db.get_messages(name, limit=20)
        if not history:
            continue

        result = await ai_suggest.analyze_relationship(name, history)
        interest = result["interest_level"]
        stage = result["relationship_stage"]

        if interest != "none":
            stage_info = relationship.get_stage_info(stage)
            contacts_db.update_contact(
                name,
                interest_level=interest,
                relationship_stage=stage,
                proactive_interval_hours=stage_info["interval_h"],
            )
            logger.info(f"  {name}: interest={interest}, stage={stage}")
            updated += 1

    _INIT_VERSION_FILE.write_text("done")

    if updated > 0:
        await tg_app.bot.send_message(
            CONFIG["tg_chat_id"],
            f"🔍 已自动分析 {len(uninitialized)} 个联系人，{updated} 个标记为感兴趣",
        )
    logger.info(f"关系初始化完成: 分析 {len(uninitialized)} 个, 标记 {updated} 个")


async def poll_once(tg_app):
    """执行一次轮询：检查新消息 -> 存数据库 -> AI 建议 -> TG 通知"""
    global _error_count

    # 确保 Chrome 运行
    chrome_ok = await cdp_core.ensure_chrome()
    if not chrome_ok:
        logger.error("Chrome failed to start")
        await tg_app.bot.send_message(CONFIG["tg_chat_id"], "⚠️ Chrome 启动失败，请检查")
        return

    # 检查新消息
    result = await ig_monitor.check_for_new()

    if result.get("error"):
        _error_count += 1
        logger.error(f"Poll error ({_error_count}): {result['error']}")
        if "login" in str(result["error"]).lower():
            await tg_app.bot.send_message(CONFIG["tg_chat_id"], "⚠️ IG 登录已过期，请手动登录")
        return

    if not result.get("login_ok"):
        await tg_app.bot.send_message(CONFIG["tg_chat_id"], "⚠️ IG 未登录，请在 Chrome 中登录")
        return

    _error_count = 0  # 成功则重置
    new_messages = result.get("new_messages", [])

    # Deep sync: enter changed conversations for full message history
    if new_messages and CONFIG["deep_sync_enabled"]:
        synced_count = 0
        for msg in new_messages[:CONFIG["deep_sync_max_per_poll"]]:
            contact_name = msg["display_name"]
            thread_id = msg.get("thread_id", "")
            try:
                ws = await cdp_core.connect()
                # Navigate back to inbox first
                await cdp_core.nav(ws, "https://www.instagram.com/direct/inbox/", 5)
                sync_result = await ig_deep_sync.sync_conversation(
                    ws, contact_name, thread_id=thread_id,
                )
                if sync_result["success"]:
                    synced_count += 1
                    logger.info(f"Deep sync {contact_name}: +{sync_result['new_messages']} msgs")
                await ws.close()
            except Exception as e:
                logger.warning(f"Deep sync failed for {contact_name}: {e}")

            if synced_count < len(new_messages[:CONFIG["deep_sync_max_per_poll"]]) - 1:
                await asyncio.sleep(random.uniform(
                    CONFIG["deep_sync_between_chats_min"],
                    CONFIG["deep_sync_between_chats_max"],
                ))

    for msg in new_messages:
        contact_name = msg["display_name"]
        incoming = msg["last_message"]

        # AI 建议（带关系阶段信息）
        history = contacts_db.get_messages(contact_name, limit=10)
        contact_info = contacts_db.get_contact(contact_name)
        stage = contact_info.get("relationship_stage", "") if contact_info else ""
        suggestions = await ai_suggest.get_suggestions(
            contact_name, incoming, history, contact_info,
            relationship_stage=stage,
        )

        # TG 通知
        await tg_bot.notify_new_message(tg_app, contact_name, incoming, suggestions)
        logger.info(f"New message from {contact_name}: {incoming[:30]}...")


async def reply_consumer(tg_app):
    """消费回复队列，统一调度 CDP 操作"""
    while _running:
        try:
            request = await asyncio.wait_for(tg_bot.reply_queue.get(), timeout=1.0)
        except asyncio.TimeoutError:
            continue

        contact = request["contact"]
        message = request["message"]
        chat_id = request.get("chat_id", CONFIG["tg_chat_id"])

        logger.info(f"Sending reply to {contact}: {message[:30]}...")
        result = await ig_sender.reply_to(contact, message)

        if result.get("success"):
            await tg_app.bot.send_message(chat_id, f"✅ 已发送给 {contact}: {message}")
        else:
            error = result.get("error", "未知错误")
            text = f"❌ 发送失败: {error}"
            if "available_contacts" in result:
                text += f"\n可用联系人: {', '.join(result['available_contacts'][:5])}"
            await tg_app.bot.send_message(chat_id, text)


async def polling_loop(tg_app):
    """IG 轮询主循环，含随机抖动和错误退避"""
    global _error_count

    while _running:
        try:
            await poll_once(tg_app)
        except Exception as e:
            _error_count += 1
            logger.exception(f"Poll exception ({_error_count}): {e}")

        # 随机抖动 ±30%
        base = CONFIG["check_interval"]
        jitter = random.uniform(0.7, 1.3)

        if _error_count >= CONFIG["max_retries"]:
            wait = 120  # 连续错误，退避 2 分钟
            logger.warning(f"Too many errors ({_error_count}), backing off {wait}s")
        elif _error_count > 0:
            wait = CONFIG["retry_delay"]
        else:
            wait = base * jitter

        logger.info(f"Next poll in {wait:.0f}s")
        await asyncio.sleep(wait)


async def relationship_loop(tg_app):
    """关系维护检查循环：定时检查到期联系人并发送 TG 提醒"""
    while _running:
        try:
            due_contacts = await relationship.check_due_contacts()
            if due_contacts:
                logger.info(f"关系检查：{len(due_contacts)} 个联系人到期")

            for contact in due_contacts:
                contact_name = contact.get("display_name", contact.get("ig_username", "?"))
                stage = contact.get("relationship_stage", "new")

                try:
                    # 获取历史消息用于 AI 生成上下文
                    history = contacts_db.get_messages(contact_name, limit=10)
                    # 生成主动开场白建议
                    openers = await relationship.generate_proactive_opener(
                        contact_name, stage, history
                    )
                    # 发送 TG 提醒（含建议 + 上次对话摘要）
                    await tg_bot.notify_proactive_reminder(tg_app, contact, openers)
                    # 成功发送后才更新 last_reminded_at
                    contacts_db.update_contact(
                        contact_name,
                        last_reminded_at=datetime.now().isoformat(),
                    )
                    logger.info(f"已发送提醒: {contact_name} ({stage})")
                except Exception as e:
                    logger.warning(f"处理联系人 {contact_name} 提醒失败: {e}")

        except Exception as e:
            logger.exception(f"关系检查循环异常: {e}")

        # 随机抖动 ±20%
        base = CONFIG["relationship_check_interval"]
        jitter = random.uniform(0.8, 1.2)
        wait = base * jitter
        logger.info(f"下次关系检查: {wait:.0f}s 后")
        await asyncio.sleep(wait)


async def main():
    """主入口：初始化 -> 启动 TG Bot -> 并行运行轮询和回复消费"""
    global _running

    logger.info("=" * 50)
    logger.info("IG-TG Bot starting...")
    logger.info(f"IG user: {CONFIG['ig_username']}")
    logger.info(f"Poll interval: {CONFIG['check_interval']}s (±30% jitter)")
    logger.info(f"Relationship check: {CONFIG['relationship_check_interval']}s (±20% jitter)")
    logger.info("=" * 50)

    # 创建截图目录
    Path(CONFIG["screenshot_dir"]).mkdir(exist_ok=True)

    # 创建 TG Bot
    tg_app = tg_bot.create_app()

    # 信号处理：优雅关闭
    loop = asyncio.get_event_loop()

    async def _shutdown():
        global _running
        logger.info("Shutdown signal received...")
        _running = False

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, lambda: asyncio.create_task(_shutdown()))

    try:
        # python-telegram-bot v20+ 正确集成方式
        await tg_app.initialize()
        await tg_app.start()
        # 清除旧的 polling session，防止 409 冲突
        await tg_app.bot.delete_webhook(drop_pending_updates=True)
        await tg_app.updater.start_polling(drop_pending_updates=True)

        # 覆盖 Telegram 命令菜单，清除旧的 OpenClaw 命令
        from telegram import BotCommand
        await tg_app.bot.set_my_commands([
            BotCommand("status", "查看 Bot 状态"),
            BotCommand("contacts", "查看联系人列表"),
            BotCommand("reply", "回复消息: /reply <联系人> <消息>"),
            BotCommand("mark", "标记兴趣: /mark <联系人> <interested|hot|none>"),
            BotCommand("stage", "设置阶段: /stage <联系人> <new|flirting|dating>"),
            BotCommand("relationship", "查看关系面板"),
        ])
        logger.info("TG Bot commands updated")

        logger.info("TG Bot started, beginning IG polling...")
        await tg_app.bot.send_message(CONFIG["tg_chat_id"], "🤖 IG-TG Bot 已启动")

        # Startup sync: determine mode and sync accordingly
        run_mode = ig_deep_sync.determine_run_mode()
        logger.info(f"Run mode: {run_mode}")

        if run_mode == "first_run":
            chrome_ok = await cdp_core.ensure_chrome()
            if chrome_ok:
                ws = await cdp_core.connect()
                await cdp_core.nav(ws, "https://www.instagram.com/direct/inbox/", 7)
                login_ok = await cdp_core.check_login(ws)
                if login_ok:
                    await ig_deep_sync.first_run_sync(ws, tg_app)
                else:
                    logger.warning("IG not logged in, skipping first run sync")
                await ws.close()
        elif run_mode in ("recovery_light", "recovery_deep"):
            chrome_ok = await cdp_core.ensure_chrome()
            if chrome_ok:
                ws = await cdp_core.connect()
                await cdp_core.nav(ws, "https://www.instagram.com/direct/inbox/", 7)
                login_ok = await cdp_core.check_login(ws)
                if login_ok:
                    await ig_deep_sync.recovery_sync(ws, tg_app, mode=run_mode)
                else:
                    logger.warning("IG not logged in, skipping recovery sync")
                await ws.close()
        else:
            # Normal mode: just update sync timestamp
            state = ig_deep_sync.load_sync_state()
            state["last_global_sync"] = datetime.now().isoformat()
            ig_deep_sync.save_sync_state(state)

        # AI analyze relationships (runs after sync so it has more chat data)
        await init_relationships(tg_app)

        # return_exceptions=True 防止一个任务崩溃杀死全部
        await asyncio.gather(
            polling_loop(tg_app),
            reply_consumer(tg_app),
            relationship_loop(tg_app),
            return_exceptions=True
        )
    except Exception as e:
        logger.exception(f"Fatal error: {e}")
    finally:
        logger.info("Shutting down...")
        await tg_app.updater.stop()
        await tg_app.stop()
        await tg_app.shutdown()
        logger.info("Bye!")


if __name__ == "__main__":
    asyncio.run(main())
