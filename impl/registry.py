"""impl/registry.py -- 平台注册表。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Type

from interfaces import PlatformMonitor, PlatformSender, MessageSyncer


@dataclass
class PlatformEntry:
    monitor_cls: Type[PlatformMonitor]
    sender_cls: Type[PlatformSender]
    syncer_cls: Type[MessageSyncer] | None = None


_REGISTRY: dict[str, PlatformEntry] = {}


def register(platform_id: str, entry: PlatformEntry) -> None:
    _REGISTRY[platform_id] = entry


def get_entry(platform_id: str) -> PlatformEntry:
    if platform_id not in _REGISTRY:
        raise KeyError(f"未注册的平台: {platform_id}")
    return _REGISTRY[platform_id]


def list_platforms() -> list[str]:
    return list(_REGISTRY.keys())


# 默认注册（模块加载时执行）
def _auto_register():
    from impl.platforms.ig.monitor import IGMonitor
    from impl.platforms.ig.sender import IGSender
    from impl.platforms.ig.syncer import IGMessageSyncer

    register("instagram", PlatformEntry(
        monitor_cls=IGMonitor,
        sender_cls=IGSender,
        syncer_cls=IGMessageSyncer,
    ))

    from impl.platforms.tiktok.monitor import TKMonitor
    from impl.platforms.tiktok.sender import TKSender
    from impl.platforms.tiktok.syncer import TKMessageSyncer

    register("tiktok", PlatformEntry(
        monitor_cls=TKMonitor,
        sender_cls=TKSender,
        syncer_cls=TKMessageSyncer,
    ))


_auto_register()
