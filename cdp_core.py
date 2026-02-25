#!/usr/bin/env python3
"""CDP 通信基础层 - Chrome DevTools Protocol 封装"""

import asyncio
import json
import base64
import os
import subprocess
import urllib.request
import logging
from datetime import datetime

import websockets
from config import CONFIG

logger = logging.getLogger(__name__)

_msg_id = 0
_cdp_lock = asyncio.Lock()

CDP_TIMEOUT = 30  # CDP 通信超时（秒）


def next_id():
    """生成递增的消息 ID"""
    global _msg_id
    _msg_id += 1
    return _msg_id


async def get_ws_url(port=None):
    """获取 Chrome DevTools WebSocket URL

    如果没有可用页面，自动创建新标签页。
    """
    port = port or CONFIG["cdp_port"]
    url = f"http://localhost:{port}/json"

    try:
        # 使用 asyncio.to_thread 避免同步 HTTP 阻塞事件循环
        def _fetch_pages():
            req = urllib.request.Request(url)
            with urllib.request.urlopen(req, timeout=5) as resp:
                return json.loads(resp.read().decode())
        pages = await asyncio.to_thread(_fetch_pages)
    except Exception as e:
        raise ConnectionError(f"无法连接 Chrome CDP（端口 {port}）: {e}")

    # 过滤出 page 类型的标签页
    targets = [p for p in pages if p.get("type") == "page"]

    if not targets:
        # 无页面，创建新标签页
        logger.info("无可用标签页，创建新标签页")
        new_url = f"http://localhost:{port}/json/new"
        def _create_tab():
            req = urllib.request.Request(new_url, method="PUT")
            with urllib.request.urlopen(req, timeout=5) as resp:
                return json.loads(resp.read().decode())
        new_page = await asyncio.to_thread(_create_tab)
        ws_url = new_page.get("webSocketDebuggerUrl")
        if not ws_url:
            raise ConnectionError("创建新标签页失败：未返回 webSocketDebuggerUrl")
        return ws_url

    ws_url = targets[0].get("webSocketDebuggerUrl")
    if not ws_url:
        raise ConnectionError("未找到 webSocketDebuggerUrl")
    return ws_url


async def cdp(ws, method, params=None, timeout=CDP_TIMEOUT):
    """发送 CDP 命令并等待响应

    带超时机制，防止永久阻塞。
    """
    mid = next_id()
    msg = {"id": mid, "method": method}
    if params:
        msg["params"] = params
    await ws.send(json.dumps(msg))

    while True:
        raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
        resp = json.loads(raw)
        if resp.get("id") == mid:
            if "error" in resp:
                raise RuntimeError(f"CDP 错误: {resp['error']}")
            return resp.get("result", {})
        # 忽略事件通知，继续等待匹配的响应


async def js(ws, expression, timeout=CDP_TIMEOUT):
    """执行 JavaScript 表达式并返回结果值"""
    result = await cdp(ws, "Runtime.evaluate", {
        "expression": expression,
        "returnByValue": True,
        "awaitPromise": True
    }, timeout=timeout)

    exception = result.get("exceptionDetails")
    if exception:
        raise RuntimeError(f"JS 执行错误: {exception}")

    remote_obj = result.get("result", {})
    return remote_obj.get("value")


async def js_with_args(ws, function_declaration, args=None, timeout=CDP_TIMEOUT):
    """使用 Runtime.callFunctionOn 传参执行 JS

    避免字符串拼接导致的注入风险。

    用法：
        result = await js_with_args(ws,
            "function(name) { return document.querySelector('span').textContent === name; }",
            args=[{"value": "冰冰"}]
        )
    """
    # 先获取全局对象作为 objectId
    global_result = await cdp(ws, "Runtime.evaluate", {
        "expression": "globalThis",
        "returnByValue": False
    }, timeout=timeout)
    object_id = global_result.get("result", {}).get("objectId")
    if not object_id:
        raise RuntimeError("无法获取全局对象")

    call_params = {
        "functionDeclaration": function_declaration,
        "objectId": object_id,
        "returnByValue": True,
        "awaitPromise": True
    }
    if args:
        call_params["arguments"] = args

    result = await cdp(ws, "Runtime.callFunctionOn", call_params, timeout=timeout)

    exception = result.get("exceptionDetails")
    if exception:
        raise RuntimeError(f"JS 执行错误: {exception}")

    remote_obj = result.get("result", {})
    return remote_obj.get("value")


async def nav(ws, url, wait=5):
    """导航到指定 URL 并等待页面加载"""
    await cdp(ws, "Page.navigate", {"url": url})
    await asyncio.sleep(wait)


async def go_back(ws, wait=3):
    """浏览器后退（模拟点击返回），比 Page.navigate 更自然。"""
    entries = await cdp(ws, "Page.getNavigationHistory", {})
    idx = entries.get("currentIndex", 0)
    if idx > 0:
        items = entries.get("entries", [])
        target = items[idx - 1]
        await cdp(ws, "Page.navigateToHistoryEntry", {"entryId": target["id"]})
        await asyncio.sleep(wait)
        return True
    return False


async def screenshot(ws, path=None):
    """截图并保存到文件

    默认保存到 CONFIG["screenshot_dir"] 目录。
    """
    # 确保截图目录存在
    screenshot_dir = CONFIG["screenshot_dir"]
    os.makedirs(screenshot_dir, exist_ok=True)

    if path is None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(screenshot_dir, f"screenshot_{timestamp}.png")

    result = await cdp(ws, "Page.captureScreenshot", {"format": "png"})
    img_data = base64.b64decode(result["data"])
    with open(path, "wb") as f:
        f.write(img_data)

    logger.debug(f"截图已保存: {path}")
    return path


async def dismiss_popups(ws):
    """关闭 Instagram 常见弹窗（通知、Cookie 等）"""
    popup_scripts = [
        # "开启通知" 弹窗 - 点击"以后再说"
        """
        (function() {
            const btns = document.querySelectorAll('button');
            for (const b of btns) {
                if (b.textContent.includes('以后再说') || b.textContent.includes('Not Now') || b.textContent.includes('ไม่ใช่ตอนนี้')) {
                    b.click(); return 'dismissed_notification';
                }
            }
            return 'no_popup';
        })()
        """,
        # Cookie 同意弹窗
        """
        (function() {
            const btns = document.querySelectorAll('button');
            for (const b of btns) {
                if (b.textContent.includes('Allow') || b.textContent.includes('接受') || b.textContent.includes('Accept')) {
                    b.click(); return 'dismissed_cookie';
                }
            }
            return 'no_popup';
        })()
        """
    ]

    for script in popup_scripts:
        try:
            result = await js(ws, script, timeout=5)
            if result and result != "no_popup":
                logger.info(f"弹窗处理: {result}")
                await asyncio.sleep(1)
        except Exception:
            pass


async def check_login(ws):
    """检查当前页面平台是否已登录（自动识别 IG / TikTok）。

    返回 True 表示已登录，False 表示未登录。
    """
    try:
        result = await js(ws, """
            (function() {
                var host = window.location.hostname;
                var path = window.location.pathname;

                // ── TikTok ──
                if (host.includes('tiktok.com')) {
                    // 被重定向到登录页
                    if (path.startsWith('/login')) return false;
                    // 已登录：消息页有对话列表或头像菜单
                    if (document.querySelector('[data-e2e="chat-list"]')) return true;
                    if (document.querySelector('[data-e2e="profile-icon"]')) return true;
                    // 兜底：检查页面是否有用户头像（已登录标志）
                    var avatar = document.querySelector('img[alt][src*="tiktokcdn"]');
                    if (avatar) return true;
                    return false;
                }

                // ── Instagram（默认） ──
                if (path === '/accounts/login/') return false;
                var nav = document.querySelector('nav');
                if (nav) return true;
                var svg = document.querySelectorAll('svg[aria-label]');
                return svg.length > 3;
            })()
        """, timeout=10)
        return bool(result)
    except Exception as e:
        logger.warning(f"登录状态检查失败: {e}")
        return False


async def ensure_chrome(port=None, setup_script=None):
    """检查 Chrome 是否运行，未运行则自动启动

    返回 True 表示 Chrome 已就绪，False 表示启动失败。
    """
    port = port or CONFIG["cdp_port"]
    setup_script = setup_script or CONFIG["chrome_setup_script"]

    # 先检查 Chrome 是否已在运行
    try:
        url = f"http://localhost:{port}/json/version"
        # 使用 asyncio.to_thread 避免同步 HTTP 阻塞事件循环
        def _check_version():
            req = urllib.request.Request(url)
            with urllib.request.urlopen(req, timeout=3) as resp:
                return json.loads(resp.read().decode())
        info = await asyncio.to_thread(_check_version)
        logger.info(f"Chrome 已运行: {info.get('Browser', 'unknown')}")
        return True
    except Exception:
        pass

    # Chrome 未运行，尝试使用 setup_script 启动
    expanded_script = os.path.expanduser(setup_script)
    if not os.path.exists(expanded_script):
        logger.error(f"Chrome 启动脚本不存在: {expanded_script}")
        return False

    logger.info(f"启动 Chrome (端口 {port})...")
    try:
        subprocess.Popen(
            ["bash", expanded_script],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )
        # 等待 Chrome 启动
        for i in range(15):
            await asyncio.sleep(2)
            try:
                url = f"http://localhost:{port}/json/version"
                def _ping():
                    req = urllib.request.Request(url)
                    with urllib.request.urlopen(req, timeout=3):
                        return True
                await asyncio.to_thread(_ping)
                logger.info(f"Chrome 启动成功（等待 {(i+1)*2} 秒）")
                return True
            except Exception:
                continue

        logger.error("Chrome 启动超时（30秒）")
        return False
    except Exception as e:
        logger.error(f"Chrome 启动失败: {e}")
        return False


async def connect(port=None):
    """便捷连接：获取 WebSocket URL 并建立连接

    返回 websockets 连接对象，使用 async with 管理。
    """
    ws_url = await get_ws_url(port)
    return await websockets.connect(ws_url, max_size=50 * 1024 * 1024)


# 锁操作
async def acquire_lock():
    """获取 CDP 锁，防止并发访问"""
    await _cdp_lock.acquire()


def release_lock():
    """释放 CDP 锁"""
    _cdp_lock.release()
