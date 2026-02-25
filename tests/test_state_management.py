"""tests/test_state_management.py -- 状态管理单元测试。"""

import json
import os
import pytest

from impl.contacts_db_impl import JSONContactStore, message_fingerprint


# ── message_fingerprint tests ──

class TestMessageFingerprint:
    def test_deterministic(self):
        """Same inputs produce same fingerprint."""
        fp1 = message_fingerprint("alice", "hello", "2024-01-01T12:00:00")
        fp2 = message_fingerprint("alice", "hello", "2024-01-01T12:00:00")
        assert fp1 == fp2

    def test_different_content_different_fingerprint(self):
        """Different content produces different fingerprint."""
        fp1 = message_fingerprint("alice", "hello", "2024-01-01T12:00:00")
        fp2 = message_fingerprint("alice", "goodbye", "2024-01-01T12:00:00")
        assert fp1 != fp2

    def test_different_sender_different_fingerprint(self):
        """Different sender produces different fingerprint."""
        fp1 = message_fingerprint("alice", "hello", "2024-01-01T12:00:00")
        fp2 = message_fingerprint("bob", "hello", "2024-01-01T12:00:00")
        assert fp1 != fp2

    def test_timestamp_truncation(self):
        """Only first 16 chars of timestamp matter (minute-level bucket)."""
        fp1 = message_fingerprint("alice", "hello", "2024-01-01T12:00:00.000")
        fp2 = message_fingerprint("alice", "hello", "2024-01-01T12:00:59.999")
        assert fp1 == fp2  # Both truncate to "2024-01-01T12:00"

    def test_empty_timestamp(self):
        """Empty timestamp doesn't crash."""
        fp = message_fingerprint("alice", "hello", "")
        assert isinstance(fp, str) and len(fp) == 16

    def test_content_strip(self):
        """Content whitespace is stripped before hashing."""
        fp1 = message_fingerprint("alice", "hello", "2024-01-01T12:00:00")
        fp2 = message_fingerprint("alice", "  hello  ", "2024-01-01T12:00:00")
        assert fp1 == fp2

    def test_length_is_16(self):
        """Fingerprint is always 16 hex chars."""
        fp = message_fingerprint("x", "y", "2024-01-01T00:00:00")
        assert len(fp) == 16
        assert all(c in "0123456789abcdef" for c in fp)


# ── JSONContactStore CRUD tests ──

class TestJSONContactStore:
    @pytest.fixture
    def store(self, tmp_path):
        return JSONContactStore(db_path=str(tmp_path / "contacts.json"))

    def test_add_and_get_contact(self, store):
        contact = store.add_contact("alice", display_name="Alice")
        assert contact.username == "alice"
        assert contact.display_name == "Alice"

        retrieved = store.get_contact("alice")
        assert retrieved is not None
        assert retrieved.username == "alice"

    def test_get_nonexistent_contact(self, store):
        assert store.get_contact("nobody") is None

    def test_add_duplicate_returns_existing(self, store):
        c1 = store.add_contact("alice", display_name="Alice")
        c2 = store.add_contact("alice", display_name="Different")
        assert c1.username == c2.username
        # Second add should return existing, not overwrite
        assert c2.display_name == "Alice"

    def test_update_contact(self, store):
        store.add_contact("bob", display_name="Bob")
        updated = store.update_contact("bob", nickname="Bobby")
        assert updated is not None
        assert updated.nickname == "Bobby"

    def test_update_nonexistent_returns_none(self, store):
        assert store.update_contact("nobody", nickname="x") is None

    def test_delete_contact(self, store):
        store.add_contact("charlie")
        assert store.delete_contact("charlie") is True
        assert store.get_contact("charlie") is None
        assert store.delete_contact("charlie") is False

    def test_search_contacts(self, store):
        store.add_contact("alice", display_name="Alice Wang")
        store.add_contact("bob", display_name="Bob Smith")
        results = store.search_contacts("alice")
        assert len(results) == 1
        assert results[0].username == "alice"

    def test_message_dedup(self, store):
        """Same fingerprint should only be stored once."""
        store.add_contact("alice")
        ts = "2024-01-01T12:00:00"
        msg1 = store.add_message("alice", "bob", "hello", timestamp=ts)
        msg2 = store.add_message("alice", "bob", "hello", timestamp=ts)
        assert msg1 is not None
        assert msg2 is None  # duplicate
        msgs = store.get_messages("alice")
        assert len(msgs) == 1

    def test_message_limit(self, store):
        """Messages exceeding MAX_MESSAGES (500) should be truncated."""
        store.add_contact("alice")
        for i in range(510):
            store.add_message(
                "alice", "bob", f"msg_{i}",
                timestamp=f"2024-01-01T{i // 60:02d}:{i % 60:02d}:00",
            )
        msgs = store.get_messages("alice", limit=600)
        assert len(msgs) <= 500

    def test_add_message_auto_creates_contact(self, store):
        """add_message should create contact if it doesn't exist."""
        assert store.get_contact("newuser") is None
        store.add_message("newuser", "someone", "hi")
        assert store.get_contact("newuser") is not None

    def test_get_known_fingerprints(self, store):
        store.add_contact("alice")
        store.add_message("alice", "bob", "hello", timestamp="2024-01-01T12:00:00")
        store.add_message("alice", "bob", "world", timestamp="2024-01-01T12:01:00")
        fps = store.get_known_fingerprints("alice")
        assert len(fps) == 2
        assert all(isinstance(fp, str) for fp in fps)

    def test_get_due_contacts_only_interested(self, store):
        """get_due_contacts should only return contacts with interest != none."""
        store.add_contact("alice")
        # alice has default interest_level "none", should NOT be due
        due = store.get_due_contacts()
        assert len(due) == 0

        # Update alice to interested with old timestamp
        store.update_contact(
            "alice",
            interest_level="interested",
            last_proactive_at="2020-01-01T00:00:00",
        )
        due = store.get_due_contacts()
        assert len(due) == 1
        assert due[0].username == "alice"

    def test_json_corruption_raises(self, store, tmp_path):
        """Corrupted JSON file raises JSONDecodeError (not handled by _load)."""
        store.add_contact("alice")
        db_path = str(tmp_path / "contacts.json")
        with open(db_path, "w") as f:
            f.write("{invalid json!!!}")

        # _load does NOT catch JSONDecodeError -- it propagates
        with pytest.raises(json.JSONDecodeError):
            store.get_contact("alice")

    def test_missing_file_returns_empty(self, tmp_path):
        """Non-existent DB file returns empty contacts, no crash."""
        store = JSONContactStore(db_path=str(tmp_path / "nonexistent.json"))
        assert store.get_contact("alice") is None
        assert store.list_contacts() == []

    def test_list_contacts_by_category(self, store):
        store.add_contact("alice", category="friend")
        store.add_contact("bob", category="colleague")
        friends = store.list_contacts(category="friend")
        assert len(friends) == 1
        assert friends[0].username == "alice"

    def test_contact_exists(self, store):
        assert store.contact_exists("alice") is False
        store.add_contact("alice")
        assert store.contact_exists("alice") is True

    def test_get_stats(self, store):
        store.add_contact("alice")
        store.add_message("alice", "bob", "hello", timestamp="2024-01-01T12:00:00")
        stats = store.get_stats()
        assert stats["total_contacts"] == 1
        assert stats["total_messages"] == 1
