"""tests/test_ai_suggest_live.py -- AI 建议引擎真实 API 测试。

需要配置 OPENAI_API_KEY 环境变量。所有用例标记 @pytest.mark.live。
"""

from __future__ import annotations

import re
from unittest.mock import patch

import pytest

from impl.ai_suggest_impl import OpenAISuggestionEngine
from models import (
    InterestLevel,
    Message,
    OpenerContext,
    RelationshipAnalysis,
    RelationshipStage,
    SuggestionContext,
)

pytestmark = [pytest.mark.live, pytest.mark.asyncio]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def require_api_key():
    from config import CONFIG
    if not CONFIG["openai_api_key"]:
        pytest.skip("OPENAI_API_KEY not configured")


@pytest.fixture
def engine():
    return OpenAISuggestionEngine()


def _make_messages(texts: list[tuple[str, str]]) -> list[Message]:
    """辅助函数: 构造 Message 列表。texts = [(sender, content), ...]"""
    return [
        Message(id=str(i), sender=sender, content=content)
        for i, (sender, content) in enumerate(texts)
    ]


# ===========================================================================
# A1 回复建议 get_suggestions
# ===========================================================================

class TestGetSuggestions:
    """A1: 回复建议 get_suggestions。"""

    async def test_a1_1_basic_availability(self, engine):
        """A1-1: 基本可用性 -- 返回 3 条非空字符串。"""
        context = SuggestionContext(
            contact_name="测试用户",
            incoming_message="你最近在忙什么",
            conversation_history=_make_messages([
                ("me", "好久没联系了"),
                ("测试用户", "是啊 最近工作比较忙"),
                ("me", "有空出来聚聚呀"),
            ]),
        )
        result = await engine.get_suggestions(context)
        assert isinstance(result, list)
        assert len(result) == 3
        for item in result:
            assert isinstance(item, str)
            assert len(item.strip()) > 0

    async def test_a1_2_length_compliance(self, engine):
        """A1-2: 长度合规 -- 每条 <= 150 字符。"""
        context = SuggestionContext(
            contact_name="测试用户",
            incoming_message="你最近在忙什么",
            conversation_history=_make_messages([
                ("me", "好久没联系了"),
                ("测试用户", "是啊 最近工作比较忙"),
            ]),
        )
        result = await engine.get_suggestions(context)
        for item in result:
            assert len(item) <= 150, f"回复过长 ({len(item)} chars): {item!r}"

    async def test_a1_3_to_5_stage_awareness(self, engine):
        """A1-3~A1-5: 阶段感知 -- NEW / FLIRTING / DATING 三组结果不完全相同。"""
        stages = [
            RelationshipStage.NEW,
            RelationshipStage.FLIRTING,
            RelationshipStage.DATING,
        ]
        all_results: list[list[str]] = []
        for stage in stages:
            context = SuggestionContext(
                contact_name="小雅",
                incoming_message="周末有空吗",
                conversation_history=_make_messages([
                    ("me", "最近怎么样"),
                    ("小雅", "还行吧 有点无聊"),
                ]),
                relationship_stage=stage,
            )
            result = await engine.get_suggestions(context)
            assert isinstance(result, list) and len(result) > 0
            all_results.append(result)

        # 至少有一组与其他不同
        assert not (all_results[0] == all_results[1] == all_results[2]), (
            "三个阶段的结果完全相同，阶段感知未生效"
        )

    async def test_a1_6_language_matching(self, engine):
        """A1-6: 语言匹配 -- 英文消息返回至少一条含英文字母的回复。"""
        context = SuggestionContext(
            contact_name="Sarah",
            incoming_message="wanna hang out this weekend?",
            conversation_history=_make_messages([
                ("me", "hey how's it going"),
                ("Sarah", "pretty good, just chilling"),
            ]),
        )
        result = await engine.get_suggestions(context)
        assert isinstance(result, list) and len(result) > 0
        has_english = any(re.search(r"[a-zA-Z]", s) for s in result)
        assert has_english, f"返回结果中没有英文字母: {result}"

    async def test_a1_7_no_api_key(self, engine):
        """A1-7: 无 API Key -- 返回空列表，无异常。"""
        context = SuggestionContext(
            contact_name="测试用户",
            incoming_message="你好",
        )
        with patch.dict("config.CONFIG", {"openai_api_key": ""}):
            result = await engine.get_suggestions(context)
        assert result == []


# ===========================================================================
# A2 主动开场白 get_proactive_opener
# ===========================================================================

class TestGetProactiveOpener:
    """A2: 主动开场白 get_proactive_opener。"""

    async def test_a2_1_basic_availability(self, engine):
        """A2-1: 基本可用性 -- 返回 3 条非空字符串。"""
        context = OpenerContext(
            contact_name="小美",
            stage=RelationshipStage.FLIRTING,
            time_context="工作日 晚上",
            history=_make_messages([
                ("me", "上次那个咖啡店不错"),
                ("小美", "对呀 下次再去"),
                ("me", "好呀 约起来"),
                ("小美", "嗯嗯 周末看看"),
            ]),
        )
        result = await engine.get_proactive_opener(context)
        assert isinstance(result, list)
        assert len(result) == 3
        for item in result:
            assert isinstance(item, str)
            assert len(item.strip()) > 0

    async def test_a2_2_no_banned_phrases(self, engine):
        """A2-2: 不含禁语 -- 结果中不包含 "在吗"、"早安"、"吃了吗"、"最近怎么样"。"""
        context = OpenerContext(
            contact_name="小美",
            stage=RelationshipStage.FLIRTING,
            time_context="工作日 晚上",
            history=_make_messages([
                ("me", "那个展好看吗"),
                ("小美", "超棒的 推荐你也去"),
                ("me", "好 下次一起"),
            ]),
        )
        result = await engine.get_proactive_opener(context)
        banned = ["在吗", "早安", "吃了吗", "最近怎么样"]
        for item in result:
            for phrase in banned:
                assert phrase not in item, f"开场白包含禁语 '{phrase}': {item!r}"

    async def test_a2_3_with_vs_without_history(self, engine):
        """A2-3: 有历史 vs 无历史 -- 两组结果不完全相同。"""
        history = _make_messages([
            ("me", "你看了那个电影吗"),
            ("小美", "看了 超好看"),
            ("me", "对吧 结尾那段太绝了"),
            ("小美", "我都哭了"),
            ("me", "haha 泪点低"),
        ])
        ctx_with = OpenerContext(
            contact_name="小美",
            stage=RelationshipStage.FLIRTING,
            time_context="工作日 晚上",
            history=history,
        )
        ctx_without = OpenerContext(
            contact_name="小美",
            stage=RelationshipStage.FLIRTING,
            time_context="工作日 晚上",
            history=[],
        )
        result_with = await engine.get_proactive_opener(ctx_with)
        result_without = await engine.get_proactive_opener(ctx_without)
        assert result_with != result_without, (
            "有历史和无历史的结果完全相同"
        )

    async def test_a2_4_stage_difference(self, engine):
        """A2-4: 阶段差异 -- NEW vs DATING 结果不完全相同。"""
        common = dict(
            contact_name="小美",
            time_context="工作日 晚上",
            history=_make_messages([
                ("me", "哈哈 那个视频好搞笑"),
                ("小美", "对 我也笑死了"),
            ]),
        )
        ctx_new = OpenerContext(stage=RelationshipStage.NEW, **common)
        ctx_dating = OpenerContext(stage=RelationshipStage.DATING, **common)
        result_new = await engine.get_proactive_opener(ctx_new)
        result_dating = await engine.get_proactive_opener(ctx_dating)
        assert result_new != result_dating, (
            "NEW 和 DATING 阶段的结果完全相同"
        )

    async def test_a2_5_no_api_key(self, engine):
        """A2-5: 无 API Key -- 返回空列表。"""
        context = OpenerContext(contact_name="小美")
        with patch.dict("config.CONFIG", {"openai_api_key": ""}):
            result = await engine.get_proactive_opener(context)
        assert result == []


# ===========================================================================
# A3 关系分析 analyze_relationship
# ===========================================================================

class TestAnalyzeRelationship:
    """A3: 关系分析 analyze_relationship。"""

    async def test_a3_1_real_contact(self, engine):
        """A3-1: 真实联系人 -- 返回 RelationshipAnalysis，枚举类型正确。"""
        messages = _make_messages([
            ("me", "下班了吗"),
            ("小红", "刚下 好累"),
            ("me", "辛苦了 要不要喝杯咖啡"),
            ("小红", "好呀 去哪家"),
            ("me", "上次那个星巴克怎么样"),
        ])
        result = await engine.analyze_relationship("小红", messages)
        assert isinstance(result, RelationshipAnalysis)
        assert isinstance(result.interest_level, InterestLevel)
        assert isinstance(result.relationship_stage, RelationshipStage)

    async def test_a3_2_empty_messages(self, engine):
        """A3-2: 空消息 -- 返回默认值 interest_level=NONE, stage=NEW。"""
        result = await engine.analyze_relationship("未知用户", [])
        assert result.interest_level == InterestLevel.NONE
        assert result.relationship_stage == RelationshipStage.NEW

    async def test_a3_3_merchant_conversation(self, engine):
        """A3-3: 商家对话 -- interest_level == NONE。"""
        messages = _make_messages([
            ("京东客服", "您的订单已发货"),
            ("me", "好的 什么时候到"),
            ("京东客服", "物流单号: SF123456"),
            ("me", "收到 谢谢"),
            ("京东客服", "如有问题请联系客服"),
        ])
        result = await engine.analyze_relationship("京东客服", messages)
        assert result.interest_level == InterestLevel.NONE

    async def test_a3_4_flirty_conversation(self, engine):
        """A3-4: 暧昧对话 -- interest_level 为 INTERESTED 或 HOT。"""
        messages = _make_messages([
            ("me", "昨天梦到你了"),
            ("小甜", "真的吗 梦到什么了"),
            ("me", "梦到我们一起看星星 超浪漫的"),
            ("小甜", "哈哈哈 你好会撩哦"),
            ("me", "对你当然要特别一点"),
            ("小甜", "讨厌啦 人家会脸红的"),
            ("me", "那周末出来约会？就我们两个"),
            ("小甜", "好呀 去哪里"),
        ])
        result = await engine.analyze_relationship("小甜", messages)
        assert result.interest_level in (InterestLevel.INTERESTED, InterestLevel.HOT), (
            f"暧昧对话的 interest_level 应为 INTERESTED 或 HOT，实际: {result.interest_level}"
        )
