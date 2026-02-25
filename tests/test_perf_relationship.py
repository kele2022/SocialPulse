"""tests/test_perf_relationship.py -- 关系管理性能测试。"""

from __future__ import annotations

import asyncio
import json
import random
import string
import time
from datetime import datetime, timedelta

import pytest

from impl.contacts_db_impl import JSONContactStore


# ---------------------------------------------------------------------------
# Bulk data generation helper
# ---------------------------------------------------------------------------

def generate_bulk_contacts_db(
    tmp_path, num_contacts: int = 1000, messages_per_contact: int = 0,
) -> JSONContactStore:
    """Generate a JSONContactStore with large-scale test data."""
    db_path = str(tmp_path / "perf_contacts.json")

    contacts = {}
    now = datetime.now()
    interest_choices = ["none"] * 50 + ["interested"] * 30 + ["hot"] * 20  # 50/30/20
    stage_choices = ["new", "flirting", "dating"]
    interval_choices = [24, 48, 72]

    for i in range(num_contacts):
        username = f"user_{i:04d}"
        interest = random.choice(interest_choices)

        messages = []
        for j in range(messages_per_contact):
            ts = (now - timedelta(minutes=j * random.randint(1, 60))).isoformat()
            content = "".join(
                random.choices(string.ascii_letters + "你好世界测试消息", k=random.randint(10, 200))
            )
            messages.append(
                {
                    "id": f"fp_{i}_{j}",
                    "sender": random.choice(["me", username]),
                    "content": content,
                    "type": "text",
                    "timestamp": ts,
                    "fingerprint": f"fp_{i}_{j}",
                    "sync_source": "inbox_preview",
                }
            )

        chat_ago = random.randint(1, 200)
        contacts[username] = {
            "ig_username": username,
            "display_name": f"User {i}",
            "nickname": "",
            "notes": "",
            "tags": [],
            "category": "friend",
            "avatar_url": "",
            "platform": "instagram",
            "interest_level": interest,
            "relationship_stage": random.choice(stage_choices),
            "proactive_interval_hours": random.choice(interval_choices),
            "last_chat_at": (now - timedelta(hours=chat_ago)).isoformat(),
            "last_proactive_at": "",
            "last_reminded_at": "",
            "message_count": len(messages),
            "messages": messages,
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
        }

    with open(db_path, "w") as f:
        json.dump({"contacts": contacts}, f)

    return JSONContactStore(db_path=db_path)


def generate_all_due_contacts_db(
    tmp_path, num_contacts: int = 1000,
) -> JSONContactStore:
    """Generate a DB where every contact is interested/hot and past their interval."""
    db_path = str(tmp_path / "perf_all_due.json")

    contacts = {}
    now = datetime.now()

    for i in range(num_contacts):
        username = f"due_user_{i:04d}"
        interval = random.choice([24, 48, 72])
        # last_chat_at is well beyond the interval
        last_chat = (now - timedelta(hours=interval + random.randint(10, 100))).isoformat()
        contacts[username] = {
            "ig_username": username,
            "display_name": f"Due User {i}",
            "nickname": "",
            "notes": "",
            "tags": [],
            "category": "friend",
            "avatar_url": "",
            "platform": "instagram",
            "interest_level": random.choice(["interested", "hot"]),
            "relationship_stage": "new",
            "proactive_interval_hours": interval,
            "last_chat_at": last_chat,
            "last_proactive_at": "",
            "last_reminded_at": "",
            "message_count": 0,
            "messages": [],
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
        }

    with open(db_path, "w") as f:
        json.dump({"contacts": contacts}, f)

    return JSONContactStore(db_path=db_path)


# ---------------------------------------------------------------------------
# P2-1: 1000 contacts get_due_contacts
# ---------------------------------------------------------------------------

@pytest.mark.perf
class TestGetDueContactsPerf:

    def test_p2_1_get_due_1000(self, tmp_path):
        """get_due_contacts with 1000 contacts completes in < 2s."""
        db = generate_bulk_contacts_db(tmp_path, 1000, 0)

        start = time.perf_counter()
        result = db.get_due_contacts()
        elapsed = time.perf_counter() - start

        assert elapsed < 2, f"Took {elapsed:.2f}s, expected < 2s"
        assert isinstance(result, list)


# ---------------------------------------------------------------------------
# P2-2: Large file read (1000 contacts x 500 messages)
# ---------------------------------------------------------------------------

@pytest.mark.perf
class TestLargeFileRead:

    def test_p2_2_large_file_get_due(self, tmp_path):
        """get_due_contacts with 1000 contacts x 500 msgs each completes in < 5s."""
        db = generate_bulk_contacts_db(tmp_path, 1000, 500)

        start = time.perf_counter()
        result = db.get_due_contacts()
        elapsed = time.perf_counter() - start

        assert elapsed < 5, f"Took {elapsed:.2f}s, expected < 5s"
        assert isinstance(result, list)


# ---------------------------------------------------------------------------
# P2-3: High-frequency writes
# ---------------------------------------------------------------------------

@pytest.mark.perf
class TestHighFrequencyWrites:

    def test_p2_3_100_sequential_writes(self, tmp_path):
        """100 add_message calls, each < 200ms."""
        db_path = str(tmp_path / "write_perf.json")
        db = JSONContactStore(db_path=db_path)
        db.add_contact("write_user", "Write User")

        slow_count = 0
        for i in range(100):
            start = time.perf_counter()
            db.add_message(
                "write_user",
                sender="me" if i % 2 == 0 else "write_user",
                content=f"Message {i}: some content here for testing",
                timestamp=f"2025-06-01T12:{i % 60:02d}:{i % 60:02d}",
            )
            elapsed_ms = (time.perf_counter() - start) * 1000
            if elapsed_ms >= 200:
                slow_count += 1

        assert slow_count == 0, f"{slow_count}/100 writes exceeded 200ms"


# ---------------------------------------------------------------------------
# P2-4: Concurrent write safety
# ---------------------------------------------------------------------------

@pytest.mark.perf
class TestConcurrentWriteSafety:

    @pytest.mark.asyncio
    async def test_p2_4_concurrent_writes(self, tmp_path):
        """2 coroutines each writing 10 messages -- file stays valid JSON, total = 20."""
        db_path = str(tmp_path / "concurrent.json")
        db = JSONContactStore(db_path=db_path)
        db.add_contact("concurrent_user", "Concurrent User")

        async def writer(writer_id: int):
            for i in range(10):
                db.add_message(
                    "concurrent_user",
                    sender=f"writer_{writer_id}",
                    content=f"Writer {writer_id} message {i}",
                    timestamp=f"2025-07-01T{writer_id:02d}:{i:02d}:00",
                )
                # Yield to event loop to allow interleaving
                await asyncio.sleep(0)

        await asyncio.gather(writer(1), writer(2))

        # Verify file is valid JSON
        with open(db_path, "r") as f:
            data = json.load(f)

        messages = data["contacts"]["concurrent_user"]["messages"]
        assert len(messages) == 20, (
            f"Expected 20 messages, got {len(messages)} -- data loss detected"
        )


# ---------------------------------------------------------------------------
# P2-5: Full list_contacts
# ---------------------------------------------------------------------------

@pytest.mark.perf
class TestListContactsPerf:

    def test_p2_5_list_1000_contacts(self, tmp_path):
        """list_contacts on 1000-contact DB completes in < 1s."""
        db = generate_bulk_contacts_db(tmp_path, 1000, 0)

        start = time.perf_counter()
        result = db.list_contacts()
        elapsed = time.perf_counter() - start

        assert elapsed < 1, f"Took {elapsed:.2f}s, expected < 1s"
        assert len(result) == 1000


# ---------------------------------------------------------------------------
# P2-6: search_contacts
# ---------------------------------------------------------------------------

@pytest.mark.perf
class TestSearchContactsPerf:

    def test_p2_6_search_1000_contacts(self, tmp_path):
        """search_contacts('user') on 1000-contact DB completes in < 1s."""
        db = generate_bulk_contacts_db(tmp_path, 1000, 0)

        start = time.perf_counter()
        result = db.search_contacts("user")
        elapsed = time.perf_counter() - start

        assert elapsed < 1, f"Took {elapsed:.2f}s, expected < 1s"
        # All contacts have "user" in their username
        assert len(result) == 1000


# ---------------------------------------------------------------------------
# P2-7: All contacts due
# ---------------------------------------------------------------------------

@pytest.mark.perf
class TestAllDueContactsPerf:

    def test_p2_7_all_due(self, tmp_path):
        """1000 contacts all interested/hot and past interval: < 3s, ~1000 returned."""
        db = generate_all_due_contacts_db(tmp_path, 1000)

        start = time.perf_counter()
        result = db.get_due_contacts()
        elapsed = time.perf_counter() - start

        assert elapsed < 3, f"Took {elapsed:.2f}s, expected < 3s"
        # All contacts should be due (all interested/hot, all past interval)
        assert len(result) >= 950, (
            f"Expected ~1000 due contacts, got {len(result)}"
        )


# ---------------------------------------------------------------------------
# P2-8: Message deduplication
# ---------------------------------------------------------------------------

@pytest.mark.perf
class TestMessageDedupPerf:

    def test_p2_8_dedup_hit(self, tmp_path):
        """Duplicate message on contact with 500 messages: returns None in < 50ms."""
        db_path = str(tmp_path / "dedup.json")
        db = JSONContactStore(db_path=db_path)
        db.add_contact("dedup_user", "Dedup User")

        # Add 500 messages directly via JSON to avoid slow sequential add_message
        raw_db = {"contacts": {}}
        now = datetime.now()
        messages = []
        for j in range(500):
            ts = (now - timedelta(minutes=j)).isoformat()
            from impl.contacts_db_impl import message_fingerprint
            fp = message_fingerprint("me", f"Message {j}", ts)
            messages.append(
                {
                    "id": fp,
                    "sender": "me",
                    "content": f"Message {j}",
                    "type": "text",
                    "timestamp": ts,
                    "fingerprint": fp,
                    "sync_source": "inbox_preview",
                }
            )

        raw_db["contacts"]["dedup_user"] = {
            "ig_username": "dedup_user",
            "display_name": "Dedup User",
            "nickname": "",
            "notes": "",
            "tags": [],
            "category": "friend",
            "avatar_url": "",
            "platform": "instagram",
            "interest_level": "none",
            "relationship_stage": "new",
            "proactive_interval_hours": 72,
            "last_chat_at": now.isoformat(),
            "last_proactive_at": "",
            "last_reminded_at": "",
            "message_count": 500,
            "messages": messages,
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
        }

        with open(db_path, "w") as f:
            json.dump(raw_db, f)

        # Re-create store pointing at the populated file
        db = JSONContactStore(db_path=db_path)

        # Try to add a duplicate of the last message
        last_msg = messages[-1]

        start = time.perf_counter()
        result = db.add_message(
            "dedup_user",
            sender=last_msg["sender"],
            content=last_msg["content"],
            timestamp=last_msg["timestamp"],
        )
        elapsed_ms = (time.perf_counter() - start) * 1000

        assert result is None, "Expected None for duplicate message"
        assert elapsed_ms < 50, f"Took {elapsed_ms:.2f}ms, expected < 50ms"
