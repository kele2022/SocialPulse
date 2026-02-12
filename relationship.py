#!/usr/bin/env python3
"""关系管理模块 - 检查到期联系人、生成主动开场白"""

import logging
from datetime import datetime

import contacts_db
import ai_suggest

logger = logging.getLogger(__name__)

# 关系阶段定义（3级，无朋友阶段）
STAGES = {
    "new": {
        "label": "新认识",
        "emoji": "\u2728",
        "interval_h": 72,
        "style": "轻松有趣打开话题，展示自己有趣的一面，自然表达好感",
    },
    "flirting": {
        "label": "暧昧",
        "emoji": "\U0001f525",
        "interval_h": 48,
        "style": "推拉升温，制造悬念和情感共鸣，暗示约会",
    },
    "dating": {
        "label": "约会",
        "emoji": "\U0001f495",
        "interval_h": 24,
        "style": "亲密关心，创造线下见面机会，直球表达",
    },
}


def get_stage_info(stage: str) -> dict:
    """返回阶段配置，不存在则返回 new 阶段"""
    return STAGES.get(stage, STAGES["new"])


def get_time_context() -> str:
    """返回当前时间段描述，供 AI 生成时参考"""
    now = datetime.now()
    weekday = now.weekday()  # 0=Monday, 6=Sunday
    hour = now.hour

    # 周末判断
    if weekday >= 5:
        period = "周末"
    elif weekday == 4 and hour >= 18:
        period = "周五晚上"
    else:
        period = "工作日"

    # 时段判断
    if 6 <= hour < 12:
        time_of_day = "早上"
    elif 12 <= hour < 14:
        time_of_day = "中午"
    elif 14 <= hour < 18:
        time_of_day = "下午"
    elif 18 <= hour < 22:
        time_of_day = "晚上"
    else:
        time_of_day = "深夜"

    return f"{period} {time_of_day}"


def format_last_chat_ago(contact: dict) -> str:
    """格式化「上次聊天距今」的描述文本"""
    last_chat = contact.get("last_chat_at", "")
    if not last_chat:
        return "从未聊过"
    try:
        last_time = datetime.fromisoformat(last_chat)
        delta = datetime.now() - last_time
        hours = delta.total_seconds() / 3600
        if hours < 1:
            return "刚刚"
        elif hours < 24:
            return f"{int(hours)}小时前"
        else:
            days = int(hours / 24)
            return f"{days}天前"
    except (ValueError, TypeError):
        return "未知"


def get_last_chat_summary(contact_name: str, limit: int = 3) -> str:
    """获取最近几条聊天的简短摘要"""
    messages = contacts_db.get_messages(contact_name, limit=limit)
    if not messages:
        return "暂无聊天记录"
    last_msg = messages[-1]
    content = last_msg.get("content", "")
    if len(content) > 40:
        content = content[:40] + "..."
    return f'"{content}"'


async def check_due_contacts() -> list[dict]:
    """查询到期需要主动联系的联系人，附加阶段信息

    返回列表中每个 dict 包含联系人原始数据 + stage_info 字段
    """
    due_contacts = contacts_db.get_due_contacts()
    results = []
    for contact in due_contacts:
        stage = contact.get("relationship_stage", "new")
        stage_info = get_stage_info(stage)
        contact["stage_info"] = stage_info
        results.append(contact)
    return results


async def generate_proactive_opener(
    contact_name: str, stage: str, history: list
) -> list[str]:
    """生成主动开场白建议

    调用 ai_suggest.get_proactive_opener()，传入阶段 + 时间上下文
    返回 3 条开场白建议
    """
    time_ctx = get_time_context()
    stage_info = get_stage_info(stage)

    try:
        openers = await ai_suggest.get_proactive_opener(
            contact_name=contact_name,
            stage=stage,
            time_context=time_ctx,
            history=history,
        )
        return openers
    except Exception as e:
        logger.warning(f"生成主动开场白失败 ({contact_name}): {e}")
        return []
