"""tests/test_perf_ai.py -- AI 建议引擎性能测试。"""

from __future__ import annotations

import asyncio
import json
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from impl.ai_suggest_impl import (
    OpenAISuggestionEngine,
    _history_text,
    _parse_json_list,
)
from models import (
    Message,
    MessageType,
    RelationshipAnalysis,
    RelationshipStage,
    SuggestionContext,
    SyncSource,
)


def _make_message(index: int, sender: str = "them", content: str = "hello") -> Message:
    return Message(
        id=f"msg_{index}",
        sender=sender,
        content=content,
        type=MessageType.TEXT,
        timestamp=f"2025-01-01T00:{index % 60:02d}:00",
        fingerprint=f"fp_{index}",
        sync_source=SyncSource.INBOX_PREVIEW,
    )


def _mock_openai_response(content: str):
    """Build a mock ChatCompletion response object."""
    choice = MagicMock()
    choice.message.content = content
    response = MagicMock()
    response.choices = [choice]
    return response


# ---------------------------------------------------------------------------
# P1-1: 500-message history construction + limit enforcement
# ---------------------------------------------------------------------------

@pytest.mark.perf
class TestHistoryTextPerf:

    def test_p1_1_long_history_construction(self):
        """500 messages through _history_text with limit=10: < 50ms, output has 10 lines."""
        messages = [_make_message(i, sender="me" if i % 2 == 0 else "them",
                                  content=f"Message number {i} with some text")
                    for i in range(500)]

        start = time.perf_counter()
        result = _history_text(messages, contact_name="TestUser", limit=10)
        elapsed_ms = (time.perf_counter() - start) * 1000

        lines = [line for line in result.strip().split("\n") if line]
        assert len(lines) == 10, f"Expected 10 lines, got {len(lines)}"
        assert elapsed_ms < 50, f"Took {elapsed_ms:.2f}ms, expected < 50ms"


# ---------------------------------------------------------------------------
# P1-2: Concurrent AI requests
# ---------------------------------------------------------------------------

@pytest.mark.perf
class TestConcurrentAIRequests:

    @pytest.mark.asyncio
    async def test_p1_2_concurrent_get_suggestions(self):
        """10 concurrent get_suggestions calls complete within 30s, each returns 3 items."""
        mock_response = _mock_openai_response('["reply1", "reply2", "reply3"]')

        engine = OpenAISuggestionEngine()

        with patch.dict("impl.ai_suggest_impl.CONFIG",
                        {"openai_api_key": "test-key", "openai_base_url": "",
                         "openai_model": "gpt-test"}):
            with patch("impl.ai_suggest_impl._build_client") as mock_build:
                mock_client = AsyncMock()
                mock_client.chat.completions.create = AsyncMock(return_value=mock_response)
                mock_build.return_value = mock_client

                contexts = [
                    SuggestionContext(
                        contact_name=f"user_{i}",
                        incoming_message=f"Hello from user {i}",
                        conversation_history=[_make_message(j) for j in range(5)],
                        relationship_stage=RelationshipStage.NEW,
                        num_suggestions=3,
                    )
                    for i in range(10)
                ]

                start = time.perf_counter()
                results = await asyncio.gather(
                    *(engine.get_suggestions(ctx) for ctx in contexts)
                )
                elapsed = time.perf_counter() - start

                assert elapsed < 30, f"Took {elapsed:.2f}s, expected < 30s"
                for i, result in enumerate(results):
                    assert len(result) == 3, f"Result {i} has {len(result)} items, expected 3"


# ---------------------------------------------------------------------------
# P1-3: Batch relationship analysis
# ---------------------------------------------------------------------------

@pytest.mark.perf
class TestBatchRelationshipAnalysis:

    @pytest.mark.asyncio
    async def test_p1_3_batch_analyze_relationship(self):
        """50 sequential analyze_relationship calls with mock API complete quickly."""
        mock_response = _mock_openai_response(
            '{"interest_level": "interested", "relationship_stage": "flirting"}'
        )

        engine = OpenAISuggestionEngine()

        with patch.dict("impl.ai_suggest_impl.CONFIG",
                        {"openai_api_key": "test-key", "openai_base_url": "",
                         "openai_model": "gpt-test"}):
            with patch("impl.ai_suggest_impl._build_client") as mock_build:
                mock_client = AsyncMock()
                mock_client.chat.completions.create = AsyncMock(return_value=mock_response)
                mock_build.return_value = mock_client

                messages = [_make_message(j, content=f"Chat message {j}") for j in range(20)]

                start = time.perf_counter()
                results = []
                for i in range(50):
                    r = await engine.analyze_relationship(f"contact_{i}", messages)
                    results.append(r)
                elapsed = time.perf_counter() - start

                assert elapsed < 30, f"Took {elapsed:.2f}s, expected < 30s"
                for r in results:
                    assert isinstance(r, RelationshipAnalysis)
                    assert r.interest_level.value == "interested"
                    assert r.relationship_stage.value == "flirting"


# ---------------------------------------------------------------------------
# P1-4: Large string parsing
# ---------------------------------------------------------------------------

@pytest.mark.perf
class TestLargeStringParsing:

    def test_p1_4_parse_json_list_large_string(self):
        """1MB string passed to _parse_json_list completes in < 100ms."""
        # Build a valid JSON array embedded in a ~1MB string
        padding = "x" * (1024 * 1024)  # 1MB of padding
        large_text = f'{padding}\n```json\n["a", "b", "c"]\n```\n'

        start = time.perf_counter()
        result = _parse_json_list(large_text, max_items=3)
        elapsed_ms = (time.perf_counter() - start) * 1000

        assert elapsed_ms < 100, f"Took {elapsed_ms:.2f}ms, expected < 100ms"
        # The regex should find the JSON array inside the large string
        assert result == ["a", "b", "c"]


# ---------------------------------------------------------------------------
# P1-5: Emoji message performance
# ---------------------------------------------------------------------------

@pytest.mark.perf
class TestEmojiMessagePerf:

    def test_p1_5_emoji_messages(self):
        """500 messages each containing 50 emojis processed by _history_text in < 100ms."""
        emoji_block = "\U0001f600\U0001f601\U0001f602\U0001f603\U0001f604" * 10  # 50 emojis
        messages = [
            _make_message(i, sender="me" if i % 2 == 0 else "them",
                          content=f"Text {emoji_block}")
            for i in range(500)
        ]

        start = time.perf_counter()
        result = _history_text(messages, contact_name="EmojiUser", limit=500)
        elapsed_ms = (time.perf_counter() - start) * 1000

        assert elapsed_ms < 100, f"Took {elapsed_ms:.2f}ms, expected < 100ms"
        lines = [line for line in result.strip().split("\n") if line]
        assert len(lines) == 500
