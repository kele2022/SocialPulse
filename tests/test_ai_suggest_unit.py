"""tests/test_ai_suggest_unit.py -- AI 建议引擎纯函数单元测试。

测试 _parse_json_list / _history_text / _contact_notes 三个辅助函数，
无外部依赖（不涉及 OpenAI / CONFIG）。
"""

from __future__ import annotations

import pytest

from impl.ai_suggest_impl import _contact_notes, _history_text, _parse_json_list
from models import Contact, Message


# ---------------------------------------------------------------------------
# A4-1: _parse_json_list 正常 JSON
# ---------------------------------------------------------------------------

def test_parse_json_list_normal():
    """A4-1: 标准 JSON 数组应原样返回。"""
    result = _parse_json_list('["a","b","c"]')
    assert result == ["a", "b", "c"]


# ---------------------------------------------------------------------------
# A4-2: _parse_json_list markdown 包裹
# ---------------------------------------------------------------------------

def test_parse_json_list_markdown_wrapped():
    """A4-2: markdown 代码块包裹的 JSON 应被正确提取。"""
    text = '```json\n["a","b"]\n```'
    result = _parse_json_list(text)
    assert result == ["a", "b"]


# ---------------------------------------------------------------------------
# A4-3: _parse_json_list 非法字符串
# ---------------------------------------------------------------------------

def test_parse_json_list_invalid_string():
    """A4-3: 非 JSON 字符串应返回空列表。"""
    result = _parse_json_list("not json")
    assert result == []


# ---------------------------------------------------------------------------
# A4-4: _parse_json_list 超长截断
# ---------------------------------------------------------------------------

def test_parse_json_list_truncates_long_items():
    """A4-4: 单条超过 150 字符应被截断到 150。"""
    long_str = "x" * 200
    text = f'["{long_str}"]'
    result = _parse_json_list(text)
    assert len(result) == 1
    assert len(result[0]) == 150
    assert result[0] == "x" * 150


# ---------------------------------------------------------------------------
# A4-5: _parse_json_list 超数量截断
# ---------------------------------------------------------------------------

def test_parse_json_list_truncates_excess_items():
    """A4-5: 5 条内容 max_items=3 只返回前 3 条。"""
    text = '["a","b","c","d","e"]'
    result = _parse_json_list(text, max_items=3)
    assert result == ["a", "b", "c"]


# ---------------------------------------------------------------------------
# A4-6: _history_text 基本格式
# ---------------------------------------------------------------------------

def test_history_text_basic_format():
    """A4-6: 3 条 Message(me/them/me)，输出正确前缀。"""
    messages = [
        Message(id="1", sender="me", content="hello"),
        Message(id="2", sender="Alice", content="hi there"),
        Message(id="3", sender="me", content="how are you"),
    ]
    result = _history_text(messages, "Alice")
    lines = result.strip().split("\n")
    assert len(lines) == 3
    assert lines[0] == "Me: hello"
    assert lines[1] == "Alice: hi there"
    assert lines[2] == "Me: how are you"


# ---------------------------------------------------------------------------
# A4-7: _history_text limit 截断
# ---------------------------------------------------------------------------

def test_history_text_limit_truncation():
    """A4-7: 15 条消息 limit=10 只包含最后 10 条。"""
    messages = [
        Message(id=str(i), sender="me", content=f"msg{i}") for i in range(15)
    ]
    result = _history_text(messages, "Bob", limit=10)
    lines = result.strip().split("\n")
    assert len(lines) == 10
    # 应包含 msg5 到 msg14（最后 10 条）
    assert "msg5" in lines[0]
    assert "msg14" in lines[-1]


# ---------------------------------------------------------------------------
# A4-8: _contact_notes 空联系人
# ---------------------------------------------------------------------------

def test_contact_notes_none_contact():
    """A4-8: contact=None 返回空字符串。"""
    result = _contact_notes(None)
    assert result == ""


# ---------------------------------------------------------------------------
# A4-9: _contact_notes 有数据
# ---------------------------------------------------------------------------

def test_contact_notes_with_data():
    """A4-9: 含 notes+tags+nickname 的 Contact 应输出完整联系人信息。"""
    contact = Contact(
        username="alice",
        display_name="Alice",
        nickname="小A",
        notes="喜欢旅行",
        tags=("travel", "food"),
    )
    result = _contact_notes(contact)
    assert "联系人信息:" in result
    assert "备注: 喜欢旅行" in result
    assert "标签: travel, food" in result
    assert "昵称: 小A" in result
