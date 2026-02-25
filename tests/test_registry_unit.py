"""tests/test_registry_unit.py -- 平台注册表单元测试。"""

import pytest
from impl.registry import get_entry, list_platforms, register, PlatformEntry
from impl.platforms.ig.monitor import IGMonitor
from impl.platforms.ig.sender import IGSender
from impl.platforms.ig.syncer import IGMessageSyncer
from impl.platforms.tiktok.monitor import TKMonitor
from impl.platforms.tiktok.sender import TKSender
from impl.platforms.tiktok.syncer import TKMessageSyncer


def test_instagram_registered():
    entry = get_entry("instagram")
    assert entry.monitor_cls is IGMonitor
    assert entry.sender_cls is IGSender
    assert entry.syncer_cls is IGMessageSyncer


def test_tiktok_registered():
    entry = get_entry("tiktok")
    assert entry.monitor_cls is TKMonitor
    assert entry.sender_cls is TKSender
    assert entry.syncer_cls is TKMessageSyncer


def test_unregistered_platform_raises():
    with pytest.raises(KeyError, match="whatsapp"):
        get_entry("whatsapp")


def test_list_platforms():
    platforms = list_platforms()
    assert "instagram" in platforms
    assert "tiktok" in platforms


def test_register_custom_platform():
    """Register a custom platform and verify it can be retrieved."""
    from tests.mocks import MockPlatformMonitor, MockPlatformSender

    entry = PlatformEntry(
        monitor_cls=MockPlatformMonitor,
        sender_cls=MockPlatformSender,
        syncer_cls=None,
    )
    register("test_custom", entry)
    retrieved = get_entry("test_custom")
    assert retrieved.monitor_cls is MockPlatformMonitor
    assert retrieved.sender_cls is MockPlatformSender
    assert retrieved.syncer_cls is None
    assert "test_custom" in list_platforms()
