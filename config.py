#!/usr/bin/env python3
"""配置中心 - 加载 .env 并提供全局 CONFIG 字典"""

import os
from pathlib import Path
from dotenv import load_dotenv

# 加载 .env
_env_path = Path(__file__).parent / ".env"
load_dotenv(_env_path)

CONFIG = {
    # Instagram
    "ig_username": os.getenv("IG_USERNAME", ""),
    "cdp_port": int(os.getenv("CDP_PORT", "9222")),
    "chrome_setup_script": os.getenv("CHROME_SETUP_SCRIPT",
        str(Path.home() / ".claude/skills/check-ig/scripts/chrome_setup.sh")),

    # Telegram
    "tg_bot_token": os.getenv("TG_BOT_TOKEN", ""),
    "tg_chat_id": os.getenv("TG_CHAT_ID", ""),

    # OpenAI
    "openai_api_key": os.getenv("OPENAI_API_KEY", ""),
    "openai_model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),

    # 轮询设置
    "check_interval": int(os.getenv("CHECK_INTERVAL_SECONDS", "300")),
    "max_retries": int(os.getenv("MAX_RETRIES", "3")),
    "retry_delay": int(os.getenv("RETRY_DELAY_SECONDS", "30")),
    "rate_limit_backoff": int(os.getenv("RATE_LIMIT_BACKOFF_SECONDS", "600")),

    # 项目目录
    "base_dir": str(Path(__file__).parent),
    "contacts_db_path": str(Path(__file__).parent / "contacts.json"),
    "last_state_path": str(Path(__file__).parent / "last_state.json"),
    "log_dir": str(Path(__file__).parent / "logs"),
    "screenshot_dir": str(Path(__file__).parent / "screenshots"),
}
