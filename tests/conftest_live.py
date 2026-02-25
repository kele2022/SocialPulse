"""tests/conftest_live.py -- 真实浏览器 live 测试共享 fixture。"""
import asyncio
import tempfile

import pytest
import pytest_asyncio

from impl.cdp_browser import CDPBrowserAutomation
from impl.contacts_db_impl import JSONContactStore


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture(scope="session")
async def real_browser():
    """真实 CDPBrowserAutomation，整个测试会话共享一个实例。"""
    browser = CDPBrowserAutomation(use_tab_manager=False)
    ok = await browser.ensure_browser()
    assert ok, "Chrome 未就绪，请确保 Chrome 以 --remote-debugging-port=9222 启动"
    yield browser


@pytest.fixture
def tmp_contacts(tmp_path):
    """每个测试独立的临时 ContactStore。"""
    return JSONContactStore(db_path=str(tmp_path / "contacts.json"))


# ── 会话级联系人名称缓存 ──


def _is_simple_name(name: str) -> bool:
    """优先选择简单名称（无 emoji，长度合理，非系统消息）。"""
    if len(name) > 40 or "TikTok" in name or "tiktok" in name:
        return False
    for ch in name:
        cp = ord(ch)
        if cp > 0xFFFF or (0x2600 <= cp <= 0x27BF) or (0xFE00 <= cp <= 0xFE0F):
            return False
    return True


async def _warm_page_and_find_ig_contact(browser):
    """预热 IG 收件箱页面并找到可被 FIND_CONTACT_JS 匹配的联系人。

    IG 收件箱 DOM 首次渲染需要较长时间，多次访问后才稳定。
    """
    from impl.platforms.ig.monitor import IGMonitor
    from impl.platforms.ig.sender import IGSender

    _tmp = JSONContactStore(db_path=tempfile.mktemp(suffix=".json"))
    monitor = IGMonitor(browser=browser, contacts=_tmp)
    sender = IGSender(browser=browser, contacts=_tmp)

    # 多次尝试导航和抓取收件箱
    conversations = []
    for scrape_attempt in range(3):
        conn = await browser.connect()
        try:
            await browser.navigate(
                conn, "https://www.instagram.com/direct/inbox/", 5
            )
            await browser.dismiss_popups(conn)
            await asyncio.sleep(8 + scrape_attempt * 4)  # 8s, 12s, 16s
        finally:
            await conn.close()

        conversations = await monitor.scrape_inbox()
        if conversations:
            break

    if not conversations:
        return None

    # 预热: 多次访问 inbox，让 DOM 完全渲染
    for attempt in range(5):
        conn = await browser.connect()
        try:
            await browser.navigate(
                conn, "https://www.instagram.com/direct/inbox/", 5
            )
            await browser.dismiss_popups(conn)
            wait = 8 + attempt * 4  # 8s, 12s, 16s, 20s, 24s
            await asyncio.sleep(wait)

            # 尝试匹配联系人
            for conv in conversations[:7]:
                result = await sender._find_and_click_contact(conn, conv.display_name)
                if result.get("success"):
                    await browser.navigate(
                        conn, "https://www.instagram.com/direct/inbox/", 4
                    )
                    return conv.display_name

            # 尝试从 available 列表中取
            probe = await sender._find_and_click_contact(conn, "__probe__")
            available = probe.get("available", [])
            if available:
                return available[0]
        finally:
            await browser.navigate(
                conn, "https://www.instagram.com/direct/inbox/", 3
            )
            await conn.close()

    return conversations[0].display_name


async def _warm_page_and_find_tk_contact(browser):
    """预热 TK 消息页面并找到可匹配的联系人（优先简单名称）。"""
    from impl.platforms.tiktok.monitor import TKMonitor
    from impl.platforms.tiktok.sender import TKSender

    _tmp = JSONContactStore(db_path=tempfile.mktemp(suffix=".json"))
    monitor = TKMonitor(browser=browser, contacts=_tmp)
    sender = TKSender(browser=browser, contacts=_tmp)

    # 先导航到 TK 消息页（浏览器可能还在其他页面）
    pre_conn = await browser.connect()
    try:
        await browser.navigate(pre_conn, "https://www.tiktok.com/messages", 5)
        await asyncio.sleep(5)
    finally:
        await pre_conn.close()

    conversations = await monitor.scrape_inbox()
    if not conversations:
        return None

    conn = await browser.connect()
    try:
        await browser.navigate(conn, "https://www.tiktok.com/messages", 5)
        await browser.dismiss_popups(conn)
        await asyncio.sleep(5)

        probe = await sender._find_and_click_contact(conn, "__probe__")
        available = probe.get("available", [])

        if available:
            for name in available:
                if _is_simple_name(name):
                    return name
            for name in available:
                if len(name) <= 40:
                    return name
            return available[0]

        for conv in conversations:
            if _is_simple_name(conv.display_name):
                return conv.display_name
    finally:
        await browser.navigate(conn, "https://www.tiktok.com/messages", 3)
        await conn.close()

    return conversations[0].display_name


@pytest_asyncio.fixture(scope="session")
async def ig_contact_name(real_browser):
    """会话级: 找到一个可被 IG FIND_CONTACT_JS 匹配的联系人名称。"""
    name = await _warm_page_and_find_ig_contact(real_browser)
    assert name, "无法找到可用的 IG 联系人"
    print(f"\n  [session] IG contact: {name!r}")
    return name


@pytest_asyncio.fixture(scope="session")
async def tk_contact_name(real_browser):
    """会话级: 找到一个可被 TK FIND_CONTACT_JS 匹配的联系人名称（优先简单名称）。"""
    name = await _warm_page_and_find_tk_contact(real_browser)
    assert name, "无法找到可用的 TK 联系人"
    print(f"\n  [session] TK contact: {name!r}")
    return name
