#!/usr/bin/env python3
"""配置中心 - 加载 .env 并提供全局 CONFIG 字典"""

import os
from pathlib import Path
from dotenv import load_dotenv

# 加载 .env
_env_path = Path(__file__).parent / ".env"
load_dotenv(_env_path)

def _parse_list(value: str) -> list[str]:
    """解析逗号分隔列表: "ig,fb" -> ["instagram", "messenger"]"""
    _ALIASES = {"ig": "instagram", "fb": "messenger", "tk": "tiktok"}
    raw = [s.strip() for s in value.split(",") if s.strip()]
    return [_ALIASES.get(s, s) for s in raw]


def _scan_platforms() -> dict[str, dict]:
    """扫描 XX_ENABLED 环境变量，构建平台配置字典。"""
    platforms = {}
    prefix_map = {
        "IG": "instagram",
        "FB": "messenger",
        "WA": "whatsapp",
        "TK": "tiktok",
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
    # 启用的平台列表
    "enabled_platforms": _parse_list(os.getenv("ENABLED_PLATFORMS", "ig")),
    "platform_configs": _scan_platforms(),

    # Instagram（向后兼容）
    "ig_username": os.getenv("IG_USERNAME", ""),
    "cdp_port": int(os.getenv("CDP_PORT", "9222")),
    "chrome_setup_script": os.getenv("CHROME_SETUP_SCRIPT",
        str(Path.home() / ".claude/skills/check-ig/scripts/chrome_setup.sh")),

    # Telegram
    "tg_bot_token": os.getenv("TG_BOT_TOKEN", ""),
    "tg_chat_id": os.getenv("TG_CHAT_ID", ""),

    # OpenAI
    "openai_api_key": os.getenv("OPENAI_API_KEY", ""),
    "openai_base_url": os.getenv("OPENAI_BASE_URL", ""),
    "openai_model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),

    # 轮询设置
    "check_interval": int(os.getenv("CHECK_INTERVAL_SECONDS", "300")),
    "max_retries": int(os.getenv("MAX_RETRIES", "3")),
    "retry_delay": int(os.getenv("RETRY_DELAY_SECONDS", "30")),
    "rate_limit_backoff": int(os.getenv("RATE_LIMIT_BACKOFF_SECONDS", "600")),

    # 关系维护
    "relationship_check_interval": int(os.getenv("RELATIONSHIP_CHECK_INTERVAL", "1800")),

    # Deep sync - 对话详情页抓取
    "deep_sync_enabled": True,
    "deep_sync_max_per_poll": 2,
    "deep_sync_max_scrolls": 3,
    "deep_sync_scroll_wait_min": 2.0,
    "deep_sync_scroll_wait_max": 4.0,
    "deep_sync_between_chats_min": 8,
    "deep_sync_between_chats_max": 15,
    "deep_sync_timeout": 180,
    # First run - 首次运行全量同步
    "first_run_max_conversations": 50,
    "first_run_max_messages": 200,
    "first_run_max_scrolls": 20,
    "first_run_inbox_max_scrolls": 15,
    "first_run_batch_size": 5,
    "first_run_batch_pause_min": 30,
    "first_run_batch_pause_max": 60,
    # Recovery - 停机恢复
    "recovery_max_scrolls_light": 5,
    "recovery_max_scrolls_deep": 10,
    "recovery_timeout": 900,
    # Sync state
    "sync_state_path": str(Path(__file__).parent / "sync_state.json"),

    # 项目目录
    "base_dir": str(Path(__file__).parent),
    "contacts_db_path": str(Path(__file__).parent / "contacts.json"),
    "last_state_path": str(Path(__file__).parent / "last_state.json"),
    "log_dir": str(Path(__file__).parent / "logs"),
    "screenshot_dir": str(Path(__file__).parent / "screenshots"),
}
