#!/usr/bin/env python3
"""主程序入口 - 启动 TG Bot + IG 轮询，并行运行，统一错误处理"""

import asyncio
import logging
import random
import signal
from pathlib import Path

from config import CONFIG
import cdp_core
import ig_monitor
import ig_sender
import ai_suggest
import tg_bot
import contacts_db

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

    for msg in new_messages:
        contact_name = msg["display_name"]
        incoming = msg["last_message"]

        # AI 建议
        history = contacts_db.get_messages(contact_name, limit=10)
        contact_info = contacts_db.get_contact(contact_name)
        suggestions = await ai_suggest.get_suggestions(
            contact_name, incoming, history, contact_info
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


async def main():
    """主入口：初始化 -> 启动 TG Bot -> 并行运行轮询和回复消费"""
    global _running

    logger.info("=" * 50)
    logger.info("IG-TG Bot starting...")
    logger.info(f"IG user: {CONFIG['ig_username']}")
    logger.info(f"Poll interval: {CONFIG['check_interval']}s (±30% jitter)")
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
        await tg_app.updater.start_polling()

        logger.info("TG Bot started, beginning IG polling...")
        await tg_app.bot.send_message(CONFIG["tg_chat_id"], "🤖 IG-TG Bot 已启动")

        # return_exceptions=True 防止一个任务崩溃杀死全部
        await asyncio.gather(
            polling_loop(tg_app),
            reply_consumer(tg_app),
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
