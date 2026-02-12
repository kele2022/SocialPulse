"""main.py -- 新入口：asyncio.run(main())

基于 Orchestrator + ABC 架构的统一入口。
"""

from __future__ import annotations

import asyncio
import logging
import random
import signal
from pathlib import Path

from config import CONFIG
from orchestrator import Orchestrator, create_orchestrator

# 日志配置
log_dir = Path(CONFIG["log_dir"])
log_dir.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    handlers=[
        logging.FileHandler(log_dir / "ig_bot.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger("main")


async def _polling_loop(orch: Orchestrator, platform_id: str, initial_delay: float):
    """单平台轮询循环，含错位启动和错误退避。"""
    await asyncio.sleep(initial_delay)
    error_count = 0

    while orch._running:
        try:
            await orch.poll_once(platform_id)
            error_count = 0
        except Exception as e:
            error_count += 1
            logger.exception(f"[{platform_id}] Poll exception ({error_count}): {e}")

        wait = _compute_wait(error_count, platform_id)
        logger.info(f"[{platform_id}] Next poll in {wait:.0f}s")
        await asyncio.sleep(wait)


def _compute_wait(error_count: int, platform_id: str) -> float:
    """根据错误次数计算等待时间。"""
    base = CONFIG.get("check_interval", 300)
    jitter = random.uniform(0.7, 1.3)

    if error_count >= CONFIG.get("max_retries", 3):
        return 120  # 连续错误，退避 2 分钟
    elif error_count > 0:
        return CONFIG.get("retry_delay", 30)
    else:
        return base * jitter


async def main():
    """主入口。"""
    logger.info("=" * 50)
    logger.info("IG-TG Bot starting (unified architecture)...")
    logger.info(f"IG user: {CONFIG.get('ig_username', '')}")
    logger.info(f"Poll interval: {CONFIG.get('check_interval', 300)}s (±30% jitter)")
    logger.info(f"Relationship check: {CONFIG.get('relationship_check_interval', 1800)}s (±20% jitter)")
    logger.info("=" * 50)

    Path(CONFIG["screenshot_dir"]).mkdir(exist_ok=True)

    orch = create_orchestrator()

    # 信号处理
    loop = asyncio.get_event_loop()

    async def _shutdown():
        logger.info("Shutdown signal received...")
        orch.stop()

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, lambda: asyncio.create_task(_shutdown()))

    try:
        # 启动 TG Bot
        await orch.notifier.start()
        await orch.notifier.send_system_message("🤖 IG-TG Bot 已启动 (v2 架构)")

        # 启动时同步
        await orch.startup_sync()

        # AI 分析关系
        await orch.init_relationships()

        # 构建并行任务
        tasks = [
            orch.reply_consumer(),
            orch.relationship_loop(),
        ]

        stagger_delay = 0
        for platform_id in orch.monitors:
            tasks.append(_polling_loop(orch, platform_id, stagger_delay))
            stagger_delay += 30

        await asyncio.gather(*tasks, return_exceptions=True)

    except Exception as e:
        logger.exception(f"Fatal error: {e}")
    finally:
        logger.info("Shutting down...")
        await orch.notifier.stop()
        logger.info("Bye!")


if __name__ == "__main__":
    asyncio.run(main())
