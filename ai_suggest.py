#!/usr/bin/env python3
"""AI 回复建议模块 - 使用 OpenAI 生成 Instagram 消息回复建议"""

import asyncio
import json
import logging

from openai import AsyncOpenAI
from config import CONFIG

logger = logging.getLogger(__name__)


async def get_suggestions(
    contact_name: str,
    incoming_message: str,
    conversation_history: list = None,
    contact_info: dict = None,
    num_suggestions: int = 3
) -> list[str]:
    """调用 OpenAI API 生成回复建议

    降级策略：
    - OPENAI_API_KEY 未设置 -> 返回 []
    - API 调用失败 -> 记录日志，返回 []
    - 超时 10 秒 -> 返回 []

    返回: ["在呢", "好的，什么事？", "稍等一下"]
    """
    if not CONFIG["openai_api_key"]:
        return []

    try:
        client = AsyncOpenAI(api_key=CONFIG["openai_api_key"])

        # 构建历史对话文本
        history_text = ""
        if conversation_history:
            for msg in conversation_history[-10:]:  # 最近 10 条
                sender = msg.get("sender", "unknown")
                content = msg.get("content", "")
                if sender == "me":
                    history_text += f"Me: {content}\n"
                else:
                    history_text += f"{contact_name}: {content}\n"

        # 联系人备注
        notes = ""
        if contact_info:
            notes = f"联系人备注: {contact_info.get('notes', '')}, 分类: {contact_info.get('category', '')}"

        system_prompt = """你是一个帮助撰写 Instagram 私信回复的助手。
生成简短、自然、随意的回复。
匹配来信语言（中文/英文/泰文等）。
每条回复不超过 100 字符。
返回 JSON 数组格式，如 ["回复1", "回复2", "回复3"]。
只返回 JSON 数组，不要其他内容。"""

        user_prompt = f"""{notes}
最近对话:
{history_text}{contact_name}: {incoming_message}

请生成 {num_suggestions} 条回复建议（JSON 数组）:"""

        response = await asyncio.wait_for(
            client.chat.completions.create(
                model=CONFIG["openai_model"],
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}
                ],
                temperature=0.8,
                max_tokens=200
            ),
            timeout=10  # 10 秒超时
        )

        text = response.choices[0].message.content.strip()
        suggestions = json.loads(text)
        if isinstance(suggestions, list):
            return [str(s)[:100] for s in suggestions[:num_suggestions]]
        return []

    except Exception as e:
        logger.warning(f"AI suggest failed: {e}")
        return []
