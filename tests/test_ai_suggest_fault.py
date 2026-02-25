"""tests/test_ai_suggest_fault.py -- AI 建议引擎容错测试。

用 unittest.mock.patch 模拟 CONFIG 和 AsyncOpenAI，覆盖：
- C1: 输入数据畸形
- C2: OpenAI 响应异常
- C3: 并发安全
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from impl.ai_suggest_impl import OpenAISuggestionEngine
from models import (
    Contact,
    InterestLevel,
    Message,
    RelationshipAnalysis,
    RelationshipStage,
    SuggestionContext,
)

# ---------------------------------------------------------------------------
# 辅助: 构造 mock OpenAI response
# ---------------------------------------------------------------------------

_FAKE_CONFIG = {
    "openai_api_key": "sk-test-key",
    "openai_base_url": "",
    "openai_model": "gpt-4o-mini",
}


def _make_response(content: str | None) -> MagicMock:
    """构造一个 chat.completions.create 的 mock 返回值。"""
    choice = SimpleNamespace(message=SimpleNamespace(content=content))
    return SimpleNamespace(choices=[choice])


def _make_empty_choices_response() -> MagicMock:
    """构造 choices=[] 的 mock 返回值。"""
    return SimpleNamespace(choices=[])


def _mock_client(response):
    """创建一个 mock AsyncOpenAI client，其 chat.completions.create 返回 response。"""
    client = MagicMock()
    client.chat.completions.create = AsyncMock(return_value=response)
    return client


def _mock_client_raise(exc):
    """创建一个 mock AsyncOpenAI client，其 chat.completions.create 抛出异常。"""
    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=exc)
    return client


def _default_context(**overrides) -> SuggestionContext:
    """构造默认 SuggestionContext。"""
    kwargs = {
        "contact_name": "Alice",
        "incoming_message": "你好呀",
        "conversation_history": [
            Message(id="1", sender="Alice", content="嗨"),
            Message(id="2", sender="me", content="你好"),
        ],
        "relationship_stage": RelationshipStage.NEW,
        "num_suggestions": 3,
    }
    kwargs.update(overrides)
    return SuggestionContext(**kwargs)


# ---------------------------------------------------------------------------
# C1: 输入数据畸形
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_c1_1_empty_incoming_message():
    """C1-1: incoming_message="" 不崩溃。"""
    resp = _make_response('["回复1","回复2","回复3"]')
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    ctx = _default_context(incoming_message="")
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert isinstance(result, list)


@pytest.mark.asyncio
async def test_c1_2_very_long_incoming_message():
    """C1-2: incoming_message = 'x' * 10000 不崩溃不超时。"""
    resp = _make_response('["ok"]')
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    ctx = _default_context(incoming_message="x" * 10000)
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert isinstance(result, list)


@pytest.mark.asyncio
async def test_c1_3_emoji_message():
    """C1-3: 纯 emoji 消息正常返回。"""
    resp = _make_response('["可爱","好看","❤️"]')
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    ctx = _default_context(incoming_message="\U0001f60d\U0001f525\u2764\ufe0f")
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert isinstance(result, list)
    assert len(result) > 0


@pytest.mark.asyncio
async def test_c1_4_control_characters():
    """C1-4: 含 \\n\\r\\t\\0 控制字符不崩溃。"""
    resp = _make_response('["ok"]')
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    ctx = _default_context(incoming_message="hello\n\r\t\0world")
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert isinstance(result, list)


@pytest.mark.asyncio
async def test_c1_5_special_contact_name():
    """C1-5: contact_name 含特殊字符。"""
    resp = _make_response('["hi"]')
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    ctx = _default_context(contact_name='Al"ice<>&\'\x00')
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert isinstance(result, list)


@pytest.mark.asyncio
async def test_c1_6_contact_none():
    """C1-6: contact=None 正常运行。"""
    resp = _make_response('["ok"]')
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    ctx = _default_context(contact=None)
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert isinstance(result, list)


@pytest.mark.asyncio
async def test_c1_7_all_sender_me():
    """C1-7: 历史消息全部 sender='me'。"""
    resp = _make_response('["回复"]')
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    history = [Message(id=str(i), sender="me", content=f"msg{i}") for i in range(5)]
    ctx = _default_context(conversation_history=history)
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert isinstance(result, list)


@pytest.mark.asyncio
async def test_c1_8_empty_sender():
    """C1-8: sender='' 或异常值。"""
    resp = _make_response('["ok"]')
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    history = [
        Message(id="1", sender="", content="mystery"),
        Message(id="2", sender="???", content="weird"),
    ]
    ctx = _default_context(conversation_history=history)
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert isinstance(result, list)


@pytest.mark.asyncio
async def test_c1_9_num_suggestions_zero():
    """C1-9: num_suggestions=0 返回空列表。"""
    resp = _make_response('["a","b","c"]')
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    ctx = _default_context(num_suggestions=0)
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert result == []


@pytest.mark.asyncio
async def test_c1_10_num_suggestions_large():
    """C1-10: num_suggestions=100 不崩溃。"""
    resp = _make_response('["a","b","c"]')
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    ctx = _default_context(num_suggestions=100)
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert isinstance(result, list)
    # 最多返回 OpenAI 实际给出的条数
    assert len(result) <= 100


# ---------------------------------------------------------------------------
# C2: OpenAI 响应异常
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_c2_1_empty_content():
    """C2-1: response.content='' 返回空列表。"""
    resp = _make_response("")
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    ctx = _default_context()
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert result == []


@pytest.mark.asyncio
async def test_c2_2_none_content():
    """C2-2: response.content=None 返回空列表。"""
    resp = _make_response(None)
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    ctx = _default_context()
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert result == []


@pytest.mark.asyncio
async def test_c2_3_plain_text_not_json():
    """C2-3: 纯文本非 JSON 返回空列表。"""
    resp = _make_response("这是一段普通文本，不是 JSON")
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    ctx = _default_context()
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert result == []


@pytest.mark.asyncio
async def test_c2_4_truncated_json():
    """C2-4: 截断 JSON 返回空列表。"""
    resp = _make_response('["建议1", "建议')
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    ctx = _default_context()
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert result == []


@pytest.mark.asyncio
async def test_c2_5_nested_json():
    """C2-5: 嵌套 JSON [['a','b'], 'c'] — 内部数组被 str() 转换。"""
    resp = _make_response('[["a","b"], "c"]')
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    ctx = _default_context()
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    # _parse_json_list 对每一项 str()，嵌套列表变为字符串形式
    assert isinstance(result, list)
    assert len(result) == 2


@pytest.mark.asyncio
async def test_c2_6_object_not_array():
    """C2-6: 对象 {"suggestion":"xxx"} 返回空列表。"""
    resp = _make_response('{"suggestion":"xxx"}')
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    ctx = _default_context()
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert result == []


@pytest.mark.asyncio
async def test_c2_7_multi_layer_markdown():
    """C2-7: 多层 markdown 包裹应正确提取。"""
    text = '```\n```json\n["a","b","c"]\n```\n```'
    resp = _make_response(text)
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    ctx = _default_context()
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert isinstance(result, list)
    assert len(result) == 3


@pytest.mark.asyncio
async def test_c2_8_invalid_enum_in_analyze():
    """C2-8: analyze 返回非法枚举 interest_level='love' 兜底为 none/new。"""
    resp = _make_response('{"interest_level":"love","relationship_stage":"besties"}')
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    history = [Message(id="1", sender="Alice", content="hi")]
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.analyze_relationship("Alice", history)
    assert result.interest_level == InterestLevel.NONE
    assert result.relationship_stage == RelationshipStage.NEW


@pytest.mark.asyncio
async def test_c2_9_extra_fields_in_analyze():
    """C2-9: analyze 返回额外字段应正常解析忽略额外。"""
    resp = _make_response(
        '{"interest_level":"hot","relationship_stage":"flirting","extra_field":123}'
    )
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    history = [Message(id="1", sender="Alice", content="hi")]
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.analyze_relationship("Alice", history)
    assert result.interest_level == InterestLevel.HOT
    assert result.relationship_stage == RelationshipStage.FLIRTING


@pytest.mark.asyncio
async def test_c2_10_rate_limit_error():
    """C2-10: RateLimitError 不崩溃返回空列表。"""
    from openai import RateLimitError

    err_resp = MagicMock()
    err_resp.status_code = 429
    err_resp.headers = {}
    exc = RateLimitError(
        message="rate limited",
        response=err_resp,
        body={"error": {"message": "rate limited"}},
    )
    client = _mock_client_raise(exc)
    engine = OpenAISuggestionEngine()
    ctx = _default_context()
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert result == []


@pytest.mark.asyncio
async def test_c2_11_authentication_error():
    """C2-11: AuthenticationError 不崩溃。"""
    from openai import AuthenticationError

    err_resp = MagicMock()
    err_resp.status_code = 401
    err_resp.headers = {}
    exc = AuthenticationError(
        message="invalid key",
        response=err_resp,
        body={"error": {"message": "invalid key"}},
    )
    client = _mock_client_raise(exc)
    engine = OpenAISuggestionEngine()
    ctx = _default_context()
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert result == []


@pytest.mark.asyncio
async def test_c2_12_connection_error():
    """C2-12: ConnectionError 不崩溃。"""
    client = _mock_client_raise(ConnectionError("network down"))
    engine = OpenAISuggestionEngine()
    ctx = _default_context()
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert result == []


@pytest.mark.asyncio
async def test_c2_13_timeout_boundary():
    """C2-13: 接近 10s 的超时边界 — asyncio.TimeoutError 应被捕获。"""
    client = _mock_client_raise(asyncio.TimeoutError())
    engine = OpenAISuggestionEngine()
    ctx = _default_context()
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert result == []


@pytest.mark.asyncio
async def test_c2_14_empty_choices():
    """C2-14: response.choices=[] 不崩溃（IndexError 被 catch）。"""
    resp = _make_empty_choices_response()
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()
    ctx = _default_context()
    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        result = await engine.get_suggestions(ctx)
    assert result == []


# ---------------------------------------------------------------------------
# C3: 并发安全
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_c3_1_concurrent_get_suggestions():
    """C3-1: 5 个并发 get_suggestions 全部正常返回。"""
    resp = _make_response('["s1","s2","s3"]')
    client = _mock_client(resp)
    engine = OpenAISuggestionEngine()

    async def run_one(idx: int):
        ctx = _default_context(incoming_message=f"msg{idx}")
        return await engine.get_suggestions(ctx)

    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        results = await asyncio.gather(*[run_one(i) for i in range(5)])

    assert len(results) == 5
    for r in results:
        assert isinstance(r, list)
        assert len(r) == 3


@pytest.mark.asyncio
async def test_c3_2_concurrent_analyze_no_mix():
    """C3-2: 5 个并发 analyze_relationship 结果不混淆。"""
    responses = {
        "Alice": '{"interest_level":"hot","relationship_stage":"flirting"}',
        "Bob": '{"interest_level":"none","relationship_stage":"new"}',
        "Cathy": '{"interest_level":"interested","relationship_stage":"dating"}',
        "Dave": '{"interest_level":"hot","relationship_stage":"dating"}',
        "Eve": '{"interest_level":"interested","relationship_stage":"new"}',
    }
    expected = {
        "Alice": (InterestLevel.HOT, RelationshipStage.FLIRTING),
        "Bob": (InterestLevel.NONE, RelationshipStage.NEW),
        "Cathy": (InterestLevel.INTERESTED, RelationshipStage.DATING),
        "Dave": (InterestLevel.HOT, RelationshipStage.DATING),
        "Eve": (InterestLevel.INTERESTED, RelationshipStage.NEW),
    }

    call_count = 0

    async def _side_effect(**kwargs):
        nonlocal call_count
        # 从 user prompt 中提取联系人名
        user_msg = kwargs["messages"][1]["content"]
        for name in responses:
            if name in user_msg:
                call_count += 1
                return _make_response(responses[name])
        return _make_response('{"interest_level":"none","relationship_stage":"new"}')

    client = MagicMock()
    client.chat.completions.create = AsyncMock(side_effect=_side_effect)

    engine = OpenAISuggestionEngine()

    async def run_one(name: str):
        history = [Message(id="1", sender=name, content="hello")]
        return name, await engine.analyze_relationship(name, history)

    with patch("impl.ai_suggest_impl.CONFIG", _FAKE_CONFIG), \
         patch("impl.ai_suggest_impl._build_client", return_value=client):
        raw_results = await asyncio.gather(*[run_one(n) for n in responses])

    for name, analysis in raw_results:
        exp_interest, exp_stage = expected[name]
        assert analysis.interest_level == exp_interest, f"{name} interest mismatch"
        assert analysis.relationship_stage == exp_stage, f"{name} stage mismatch"
