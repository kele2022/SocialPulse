"""orchestrator.py -- 编排器 + 工厂组合根。

仅依赖 ABC 接口，不直接导入任何具体实现模块。
"""

from __future__ import annotations

import asyncio
import logging
import random
from datetime import datetime
from pathlib import Path

from interfaces import (
    BrowserAutomation, ContactStore, MessageSyncer, NotificationChannel,
    PlatformMonitor, PlatformSender, RelationshipTracker, SuggestionEngine,
)
from models import (
    CheckResult, NotificationEvent, OpenerContext, RelationshipStage,
    SuggestionContext, SyncMode, UserAction,
)
from config import CONFIG

logger = logging.getLogger(__name__)


class Orchestrator:
    """编排所有子系统，仅依赖 ABC 接口。"""

    def __init__(
        self,
        monitors: dict[str, PlatformMonitor],
        senders: dict[str, PlatformSender],
        syncers: dict[str, MessageSyncer],
        notifier: NotificationChannel,
        suggestions: SuggestionEngine,
        relationships: RelationshipTracker,
        contacts: ContactStore,
        browser: BrowserAutomation,
    ):
        self.monitors = monitors
        self.senders = senders
        self.syncers = syncers
        self.notifier = notifier
        self.suggestions = suggestions
        self.relationships = relationships
        self.contacts = contacts
        self.browser = browser
        self._running = True
        self._error_counts: dict[str, int] = {}

    async def poll_once(self, platform_id: str):
        """单平台一次轮询。"""
        monitor = self.monitors[platform_id]
        result = await monitor.check_for_new()

        if result.error:
            self._error_counts[platform_id] = self._error_counts.get(platform_id, 0) + 1
            logger.error(f"[{platform_id}] Poll error: {result.error}")
            if "login" in result.error.lower() or "登录" in result.error:
                await self.notifier.send_system_message(
                    f"⚠️ [{platform_id}] 登录已过期，请手动登录"
                )
            return

        self._error_counts[platform_id] = 0

        # Deep sync for changed conversations
        if result.new_messages and platform_id in self.syncers:
            syncer = self.syncers[platform_id]
            for msg in result.new_messages[:CONFIG.get("deep_sync_max_per_poll", 2)]:
                try:
                    await syncer.sync_conversation(
                        msg.display_name, thread_id=msg.thread_id,
                    )
                except Exception as e:
                    logger.warning(f"Deep sync failed for {msg.display_name}: {e}")

        for msg in result.new_messages:
            history = self.contacts.get_messages(msg.display_name, platform=platform_id)
            contact = self.contacts.get_contact(msg.display_name, platform=platform_id)

            stage = RelationshipStage.NEW
            if contact:
                try:
                    stage = RelationshipStage(contact.relationship_stage)
                except (ValueError, AttributeError):
                    stage = RelationshipStage.NEW

            ctx = SuggestionContext(
                contact_name=msg.display_name,
                incoming_message=msg.last_message,
                conversation_history=history,
                contact=contact,
                relationship_stage=stage,
            )
            suggestions = await self.suggestions.get_suggestions(ctx)

            event = NotificationEvent(
                event_type="new_message",
                contact_name=msg.display_name,
                message=msg.last_message,
                suggestions=tuple(suggestions),
                contact=contact,
            )
            await self.notifier.notify(event)
            logger.info(f"[{platform_id}] New message from {msg.display_name}: {msg.last_message[:30]}...")

    async def reply_consumer(self):
        """统一回复消费循环。"""
        while self._running:
            action = await self.notifier.get_pending_action(timeout=1.0)
            if not action or action.action != "reply":
                continue

            platform_id = self._resolve_platform(action.contact)
            sender = self.senders.get(platform_id)
            if not sender:
                logger.warning(f"No sender for platform {platform_id}")
                continue

            logger.info(f"Sending reply to {action.contact}: {action.message[:30]}...")
            result = await sender.reply_to(action.contact, action.message)

            # 获取 chat_id 用于回复通知
            chat_id = dict(action.extra).get("chat_id", CONFIG["tg_chat_id"])

            if result.success:
                await self.notifier.send_system_message(
                    f"✅ 已发送给 {action.contact}: {action.message}"
                )
            else:
                text = f"❌ 发送失败: {result.error}"
                if result.available_contacts:
                    text += f"\n可用联系人: {', '.join(result.available_contacts[:5])}"
                await self.notifier.send_system_message(text)

    async def relationship_loop(self):
        """关系维护循环。"""
        while self._running:
            try:
                due = await self.relationships.get_due_contacts()
                if due:
                    logger.info(f"关系检查：{len(due)} 个联系人到期")

                for contact in due:
                    try:
                        stage = RelationshipStage.NEW
                        try:
                            stage = RelationshipStage(contact.relationship_stage)
                        except (ValueError, AttributeError):
                            pass

                        history = self.contacts.get_messages(
                            contact.display_name or contact.username,
                        )
                        opener_ctx = OpenerContext(
                            contact_name=contact.display_name or contact.username,
                            stage=stage,
                            time_context=self.relationships.get_time_context(),
                            history=history,
                            contact=contact,
                        )
                        openers = await self.suggestions.get_proactive_opener(opener_ctx)

                        event = NotificationEvent(
                            event_type="proactive_reminder",
                            contact_name=contact.display_name or contact.username,
                            contact=contact,
                            openers=tuple(openers),
                        )
                        await self.notifier.notify(event)

                        # 更新 last_reminded_at
                        self.contacts.update_contact(
                            contact.username,
                            last_reminded_at=datetime.now().isoformat(),
                        )
                        logger.info(f"已发送提醒: {contact.display_name} ({contact.relationship_stage})")
                    except Exception as e:
                        logger.warning(f"处理联系人 {contact.display_name} 提醒失败: {e}")

            except Exception as e:
                logger.exception(f"关系检查循环异常: {e}")

            base = CONFIG.get("relationship_check_interval", 1800)
            jitter = random.uniform(0.8, 1.2)
            await asyncio.sleep(base * jitter)

    async def init_relationships(self):
        """首次启动时用 AI 分析所有联系人的聊天记录，自动设置兴趣和关系阶段。"""
        version_file = Path(CONFIG["base_dir"]) / ".relationship_init_v2"
        if version_file.exists():
            logger.info("关系初始化已完成，跳过")
            return

        all_contacts = self.contacts.list_contacts()
        uninitialized = [
            c for c in all_contacts
            if (c.interest_level == "none" or c.interest_level.value == "none"
                if hasattr(c.interest_level, "value") else c.interest_level == "none")
            and c.message_count > 0
        ]

        if not uninitialized:
            version_file.write_text("done")
            return

        logger.info(f"开始分析 {len(uninitialized)} 个联系人的关系状态...")
        updated = 0

        for contact in uninitialized:
            name = contact.display_name or contact.username
            history = self.contacts.get_messages(name, limit=20)
            if not history:
                continue

            analysis = await self.suggestions.analyze_relationship(name, history)
            if analysis.interest_level.value != "none":
                stage_info = self.relationships.get_stage_info(analysis.relationship_stage.value)
                self.contacts.update_contact(
                    name,
                    interest_level=analysis.interest_level.value,
                    relationship_stage=analysis.relationship_stage.value,
                    proactive_interval_hours=stage_info.interval_h,
                )
                logger.info(f"  {name}: interest={analysis.interest_level.value}, stage={analysis.relationship_stage.value}")
                updated += 1

        version_file.write_text("done")

        if updated > 0:
            await self.notifier.send_system_message(
                f"🔍 已自动分析 {len(uninitialized)} 个联系人，{updated} 个标记为感兴趣"
            )
        logger.info(f"关系初始化完成: 分析 {len(uninitialized)} 个, 标记 {updated} 个")

    async def startup_sync(self):
        """启动时同步：根据模式执行首次/恢复同步。"""
        for platform_id, syncer in self.syncers.items():
            try:
                run_mode = syncer.determine_run_mode()
                logger.info(f"[{platform_id}] Run mode: {run_mode.value}")

                async def _notify(text):
                    await self.notifier.send_system_message(text)

                if run_mode == SyncMode.FIRST_RUN:
                    await syncer.first_run_sync(notify_callback=_notify)
                elif run_mode in (SyncMode.RECOVERY_LIGHT, SyncMode.RECOVERY_DEEP):
                    await syncer.recovery_sync(mode=run_mode, notify_callback=_notify)
                else:
                    # Normal mode - just log
                    logger.info(f"[{platform_id}] Normal mode, no startup sync needed")
            except Exception as e:
                logger.error(f"[{platform_id}] Startup sync error: {e}")

    def _resolve_platform(self, contact_name: str) -> str:
        """按联系人名称查找其所在平台。"""
        for pid in self.monitors:
            if self.contacts.contact_exists(contact_name, platform=pid):
                return pid
        return list(self.monitors.keys())[0] if self.monitors else "instagram"

    def stop(self):
        self._running = False


# ── 工厂函数（组合根） ──

def create_orchestrator(enabled_platforms: list[str] | None = None) -> Orchestrator:
    """组装所有依赖。这是唯一的组合根。"""
    from impl.cdp_browser import CDPBrowserAutomation
    from impl.contacts_db_impl import JSONContactStore
    from impl.tg_bot_impl import TelegramChannel
    from impl.ai_suggest_impl import OpenAISuggestionEngine
    from impl.relationship_impl import DefaultRelationshipTracker
    from impl.registry import get_entry

    if enabled_platforms is None:
        enabled_platforms = CONFIG.get("enabled_platforms", ["instagram"])

    # 多平台时启用 TabManager，每平台专属 Tab
    use_tab_manager = len(enabled_platforms) > 1
    browser = CDPBrowserAutomation(use_tab_manager=use_tab_manager)
    contacts = JSONContactStore()
    suggestions = OpenAISuggestionEngine()
    relationships = DefaultRelationshipTracker(contacts=contacts)
    notifier = TelegramChannel(contacts=contacts, relationships=relationships)

    monitors: dict[str, PlatformMonitor] = {}
    senders: dict[str, PlatformSender] = {}
    syncers: dict[str, MessageSyncer] = {}

    for pid in enabled_platforms:
        entry = get_entry(pid)
        monitors[pid] = entry.monitor_cls(browser=browser, contacts=contacts)
        senders[pid] = entry.sender_cls(browser=browser, contacts=contacts)
        if entry.syncer_cls:
            syncers[pid] = entry.syncer_cls(browser=browser, contacts=contacts)

    return Orchestrator(
        monitors=monitors,
        senders=senders,
        syncers=syncers,
        notifier=notifier,
        suggestions=suggestions,
        relationships=relationships,
        contacts=contacts,
        browser=browser,
    )
