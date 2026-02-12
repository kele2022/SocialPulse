"""impl/ai_suggest_impl.py -- OpenAISuggestionEngine: 封装 ai_suggest.py 为 SuggestionEngine ABC 实现。"""

from __future__ import annotations

import ai_suggest as _ai
from interfaces import SuggestionEngine
from models import (
    InterestLevel, Message, OpenerContext, RelationshipAnalysis,
    RelationshipStage, SuggestionContext,
)


class OpenAISuggestionEngine(SuggestionEngine):
    """基于 OpenAI 的 AI 建议引擎，委托 ai_suggest.py。"""

    async def get_suggestions(self, context: SuggestionContext) -> list[str]:
        # 将 Message dataclass 列表转为 ai_suggest 期望的 dict 列表
        history_dicts = _messages_to_dicts(context.conversation_history)
        contact_dict = _contact_to_dict(context.contact) if context.contact else None
        stage = context.relationship_stage.value if isinstance(
            context.relationship_stage, RelationshipStage
        ) else str(context.relationship_stage)

        return await _ai.get_suggestions(
            contact_name=context.contact_name,
            incoming_message=context.incoming_message,
            conversation_history=history_dicts,
            contact_info=contact_dict,
            num_suggestions=context.num_suggestions,
            relationship_stage=stage,
        )

    async def get_proactive_opener(self, context: OpenerContext) -> list[str]:
        history_dicts = _messages_to_dicts(context.history)
        contact_dict = _contact_to_dict(context.contact) if context.contact else None
        stage = context.stage.value if isinstance(
            context.stage, RelationshipStage
        ) else str(context.stage)

        return await _ai.get_proactive_opener(
            contact_name=context.contact_name,
            stage=stage,
            time_context=context.time_context,
            history=history_dicts,
            contact_info=contact_dict,
        )

    async def analyze_relationship(
        self, contact_name: str, conversation_history: list[Message],
    ) -> RelationshipAnalysis:
        history_dicts = _messages_to_dicts(conversation_history)
        result = await _ai.analyze_relationship(contact_name, history_dicts)
        return RelationshipAnalysis(
            interest_level=InterestLevel(result.get("interest_level", "none")),
            relationship_stage=RelationshipStage(result.get("relationship_stage", "new")),
        )


def _messages_to_dicts(messages: list[Message]) -> list[dict]:
    """将 Message dataclass 列表转为 dict 列表（兼容旧 ai_suggest API）。"""
    if not messages:
        return []
    return [
        {
            "id": m.id,
            "sender": m.sender,
            "content": m.content,
            "type": m.type.value if hasattr(m.type, "value") else m.type,
            "timestamp": m.timestamp,
            "fingerprint": m.fingerprint,
            "sync_source": m.sync_source.value if hasattr(m.sync_source, "value") else m.sync_source,
        }
        for m in messages
    ]


def _contact_to_dict(contact) -> dict:
    """将 Contact dataclass 转为 dict（兼容旧 ai_suggest API）。"""
    if contact is None:
        return {}
    return {
        "ig_username": contact.username,
        "display_name": contact.display_name,
        "nickname": contact.nickname,
        "notes": contact.notes,
        "tags": list(contact.tags),
        "category": contact.category,
        "platform": contact.platform,
        "interest_level": contact.interest_level.value if hasattr(contact.interest_level, "value") else contact.interest_level,
        "relationship_stage": contact.relationship_stage.value if hasattr(contact.relationship_stage, "value") else contact.relationship_stage,
    }
