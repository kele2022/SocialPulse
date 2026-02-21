#!/usr/bin/env python3
"""测试: 用户普通 Chrome 已运行时, ensure_chrome() 的行为"""
import asyncio
import subprocess
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s: %(message)s")

import cdp_core


def check_chrome_processes():
    r = subprocess.run(
        ["bash", "-c", 'ps aux | grep "[G]oogle Chrome" | grep -v Helper | grep -v node'],
        capture_output=True, text=True,
    )
    lines = [l for l in r.stdout.strip().split("\n") if l]
    print(f"    Chrome 主进程数量: {len(lines)}")
    for l in lines:
        if "remote-debugging" in l:
            print("    → 调试 Chrome (IG 专用)")
        else:
            print("    → 普通 Chrome (用户的)")
    return lines


async def test():
    print("=" * 50)
    print("场景: 用户普通 Chrome 已运行, 无调试端口")
    print("=" * 50)

    print("\n[0] 测试前 Chrome 状态:")
    check_chrome_processes()

    # 1. ensure_chrome
    print("\n[1] 调用 ensure_chrome()...")
    ok = await cdp_core.ensure_chrome()
    print(f"    返回: {ok}")

    # 2. 检查 Chrome 进程变化
    print("\n[2] ensure_chrome 后 Chrome 状态:")
    lines = check_chrome_processes()

    user_alive = any("remote-debugging" not in l for l in lines)
    debug_alive = any("remote-debugging" in l for l in lines)
    status = "killed" if not user_alive else "alive"
    print(f"\n    用户 Chrome: {status}")
    print(f"    调试 Chrome: {'started' if debug_alive else 'not started'}")

    if not ok:
        print("\n[3] ensure_chrome 返回 False, 跳过连接测试")
        return

    # 3. 测试连接
    print("\n[3] 调用 connect()...")
    try:
        conn = await cdp_core.connect()
        url = await cdp_core.js(conn, "window.location.href")
        print(f"    连接成功, 页面: {url}")
        await conn.close()
    except Exception as e:
        print(f"    连接失败: {e}")

    # 4. 测试 TikTok 抓取
    print("\n[4] 测试 TikTok 收件箱抓取...")
    try:
        conn = await cdp_core.connect()
        await cdp_core.nav(conn, "https://www.tiktok.com/messages", 6)
        from impl.platforms.tiktok.scripts import SCRAPE_INBOX_JS
        raw = await cdp_core.js(conn, SCRAPE_INBOX_JS, timeout=15)
        if raw:
            import json
            data = json.loads(raw)
            print(f"    抓到 {len(data)} 个对话")
        else:
            print("    收件箱为空或未登录")
        await conn.close()
    except Exception as e:
        print(f"    TK 抓取失败: {e}")

    print("\n[5] 最终 Chrome 状态:")
    check_chrome_processes()

    print("\n" + "=" * 50)
    print("测试完成")
    print("=" * 50)


if __name__ == "__main__":
    asyncio.run(test())
