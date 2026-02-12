"""impl/ai_suggest_impl.py -- OpenAISuggestionEngine: AI 建议引擎实现。"""

from __future__ import annotations

import asyncio
import json
import logging
import re

from openai import AsyncOpenAI

from config import CONFIG
from interfaces import SuggestionEngine
from models import (
    Contact, InterestLevel, Message, OpenerContext, RelationshipAnalysis,
    RelationshipStage, SuggestionContext,
)

logger = logging.getLogger(__name__)

_STAGE_HINTS = {
    "new": "当前阶段：新认识。风格要求：轻松有趣，展示高价值，自然表达好感，不要太热情。",
    "flirting": "当前阶段：暧昧期。风格要求：推拉升温，制造悬念和情感共鸣，适度暧昧，暗示约会。",
    "dating": "当前阶段：约会期。风格要求：亲密关心，直球表达，创造线下见面机会。",
}

_STAGE_OPENER_PROMPTS = {
    "new": "她是新认识的人。找自然切入点，不要太热情，保持适当距离感，像随手分享给朋友一样自然。",
    "flirting": "你们处于暧昧期。可以更大胆，适度推拉，创造两人专属的话题和默契，让她感觉被特别对待。",
    "dating": "你们在约会阶段。直接亲密，主动创造见面机会，可以用宠溺/调侃的语气，像情侣日常。",
}

_SUGGESTIONS_SYSTEM = """你是一位情感社交高手，擅长帮助男性通过 Instagram 私信与女性朋友发展亲密关系。

核心原则：
- 不要舔狗、不卑不亢，保持高价值感和幽默感
- 回复要有推拉感：适当调侃、制造悬念、引发好奇
- 善用暧昧升级：从朋友聊天自然过渡到暧昧，不要突兀
- 多用开放式问题引导她主动分享，避免查户口式提问
- 适时展示生活态度和个人魅力，而不是一味迎合
- 匹配她的语言（中文/英文/泰文等），语气比她稍微冷一点点
- 每条回复简短有力，不超过 100 字符

回复风格梯度（根据对话亲密度递进）：
1. 初期：轻松幽默、若即若离、制造话题
2. 中期：适度关心、偶尔暧昧、创造共同话题
3. 后期：直接表达、制造约会机会、升温亲密感

返回 JSON 数组格式，如 ["回复1", "回复2", "回复3"]。
三条建议分别对应：保守、适中、大胆 三种升级力度。
只返回 JSON 数组，不要其他内容。"""

_OPENER_SYSTEM = """你是一位情感社交高手，擅长帮助男性主动发起 Instagram 私信对话。

核心原则：
- "有事分享"而非"无事打扰"——每条消息都要有内容，像随手分享给朋友
- 绝对禁止：早安/在吗/想你了/打扰了/吃了吗/最近怎么样——这些都是无聊开场
- 保持高价值感，让她觉得你生活丰富有趣，顺便想到她

5 种好的主动开场方式（优先级从高到低）：
1. 分享型：分享你看到/经历的有趣事物，"刚看到一个xxx，笑死"
2. 关联型：把她和某个话题自然关联，"路过xxx想到你说的那个..."
3. 邀约型：直接但自然的邀请，"这周六有个xxx，一起？"
4. 互动型：发起轻松互动，发个有趣的图/梗/投票
5. 问询型：带有具体场景的询问，"你上次说的那个xxx后来怎样了"

返回 JSON 数组格式，如 ["开场白1", "开场白2", "开场白3"]。
三条建议分别对应：轻松随意 / 有趣幽默 / 大胆推进 三种风格。
每条不超过 100 字符。只返回 JSON 数组，不要其他内容。"""

_ANALYZE_SYSTEM = """你是一位情感分析专家。根据联系人名称和聊天记录分析关系状态。

这是一个男性用户的 Instagram 私信联系人。请判断：

1. interest_level（分类）：
   - "none": 明确是以下情况之一：商家/品牌账号、男性朋友、系统消息、客服
   - "interested": 个人联系人（尤其是女性），有聊天互动
   - "hot": 聊天中有明显暧昧、调情、约会相关内容

**重要**：如果无法确定性别或类别，默认标为 "interested"。宁可多标不要漏标。
只有明确是商家/男性/系统时才标 "none"。

2. relationship_stage（关系阶段）：
   - "new": 刚开始聊，互动很少
   - "flirting": 有暧昧/调情倾向
   - "dating": 已约会或讨论见面

返回 JSON 对象，如 {"interest_level": "interested", "relationship_stage": "new"}
只返回 JSON 对象，不要其他内容。"""


def _build_client() -> AsyncOpenAI:
    kwargs = {"api_key": CONFIG["openai_api_key"]}
    if CONFIG["openai_base_url"]:
        kwargs["base_url"] = CONFIG["openai_base_url"]
    return AsyncOpenAI(**kwargs)


def _history_text(messages: list[Message], contact_name: str, limit: int = 10) -> str:
    text = ""
    for msg in messages[-limit:]:
        if msg.sender == "me":
            text += f"Me: {msg.content}\n"
        else:
            text += f"{contact_name}: {msg.content}\n"
    return text


def _contact_notes(contact: Contact | None) -> str:
    if not contact:
        return ""
    parts = []
    if contact.notes:
        parts.append(f"备注: {contact.notes}")
    if contact.tags:
        parts.append(f"标签: {', '.join(contact.tags)}")
    if contact.nickname:
        parts.append(f"昵称: {contact.nickname}")
    if contact.category:
        parts.append(f"分类: {contact.category}")
    return "联系人信息: " + "; ".join(parts) if parts else ""


def _parse_json_list(text: str, max_items: int = 3) -> list[str]:
    text = text.strip()
    if "```" in text:
        m = re.search(r'\[.*?\]', text, re.DOTALL)
        if m:
            text = m.group(0)
    try:
        result = json.loads(text)
        if isinstance(result, list):
            return [str(s)[:150] for s in result[:max_items]]
    except (json.JSONDecodeError, TypeError):
        pass
    return []


class OpenAISuggestionEngine(SuggestionEngine):
    """基于 OpenAI 的 AI 建议引擎。"""

    async def get_suggestions(self, context: SuggestionContext) -> list[str]:
        if not CONFIG["openai_api_key"]:
            return []

        try:
            client = _build_client()
            stage = (
                context.relationship_stage.value
                if isinstance(context.relationship_stage, RelationshipStage)
                else str(context.relationship_stage)
            )
            hist = _history_text(context.conversation_history, context.contact_name)
            notes = _contact_notes(context.contact)
            stage_hint = _STAGE_HINTS.get(stage, "")

            user_prompt = (
                f"{notes}\n{stage_hint}\n"
                f"最近对话:\n{hist}"
                f"{context.contact_name}: {context.incoming_message}\n\n"
                f"根据当前对话氛围和关系阶段，生成 {context.num_suggestions} 条回复建议（保守/适中/大胆）:"
            )

            response = await asyncio.wait_for(
                client.chat.completions.create(
                    model=CONFIG["openai_model"],
                    messages=[
                        {"role": "system", "content": _SUGGESTIONS_SYSTEM},
                        {"role": "user", "content": user_prompt},
                    ],
                    temperature=0.8,
                    max_tokens=200,
                ),
                timeout=10,
            )

            content = response.choices[0].message.content
            if not content:
                return []
            return _parse_json_list(content, max_items=context.num_suggestions)

        except Exception as e:
            logger.warning(f"AI suggest failed: {e}")
            return []

    async def get_proactive_opener(self, context: OpenerContext) -> list[str]:
        if not CONFIG["openai_api_key"]:
            return []

        try:
            client = _build_client()
            stage = (
                context.stage.value
                if isinstance(context.stage, RelationshipStage)
                else str(context.stage)
            )
            hist = _history_text(context.history, context.contact_name)
            notes = _contact_notes(context.contact)
            stage_instruction = _STAGE_OPENER_PROMPTS.get(stage, _STAGE_OPENER_PROMPTS["new"])
            time_hint = (
                f"当前时间: {context.time_context}。请根据时间段选择合适的话题方向。"
                if context.time_context else ""
            )

            user_prompt = (
                f"对象: {context.contact_name}\n{stage_instruction}\n{time_hint}\n{notes}\n\n"
                f"{'最近对话记录:' if hist else '（暂无对话记录，需要找话题破冰）'}\n{hist}\n"
                f"请生成 3 条主动开场白（轻松随意 / 有趣幽默 / 大胆推进）:"
            )

            response = await asyncio.wait_for(
                client.chat.completions.create(
                    model=CONFIG["openai_model"],
                    messages=[
                        {"role": "system", "content": _OPENER_SYSTEM},
                        {"role": "user", "content": user_prompt},
                    ],
                    temperature=0.9,
                    max_tokens=300,
                ),
                timeout=10,
            )

            content = response.choices[0].message.content
            if not content:
                return []
            return _parse_json_list(content, max_items=3)

        except Exception as e:
            logger.warning(f"AI proactive opener failed: {e}")
            return []

    async def analyze_relationship(
        self, contact_name: str, conversation_history: list[Message],
    ) -> RelationshipAnalysis:
        default = RelationshipAnalysis(
            interest_level=InterestLevel.NONE,
            relationship_stage=RelationshipStage.NEW,
        )

        if not CONFIG["openai_api_key"] or not conversation_history:
            return default

        try:
            client = _build_client()
            history_text = ""
            for msg in conversation_history[-20:]:
                prefix = "我" if msg.sender == "me" else contact_name
                history_text += f"{prefix}: {msg.content}\n"

            user_prompt = (
                f"联系人: {contact_name}\n\n聊天记录:\n{history_text}\n请分析这段对话中的关系状态:"
            )

            response = await asyncio.wait_for(
                client.chat.completions.create(
                    model=CONFIG["openai_model"],
                    messages=[
                        {"role": "system", "content": _ANALYZE_SYSTEM},
                        {"role": "user", "content": user_prompt},
                    ],
                    temperature=0.3,
                    max_tokens=100,
                ),
                timeout=10,
            )

            content = response.choices[0].message.content
            if not content:
                return default

            text = content.strip()
            if "```" in text:
                m = re.search(r'\{.*?\}', text, re.DOTALL)
                if m:
                    text = m.group(0)

            result = json.loads(text)
            interest = result.get("interest_level", "none")
            stage = result.get("relationship_stage", "new")
            if interest not in ("none", "interested", "hot"):
                interest = "none"
            if stage not in ("new", "flirting", "dating"):
                stage = "new"

            return RelationshipAnalysis(
                interest_level=InterestLevel(interest),
                relationship_stage=RelationshipStage(stage),
            )

        except Exception as e:
            logger.warning(f"AI analyze relationship failed ({contact_name}): {e}")
            return default
