# Tantan 接入开发文档

## 目录

1. [架构概览](#1-架构概览)
2. [环境与依赖](#2-环境与依赖)
3. [tantan_core.py — 设备管理层](#3-tantan_corepy--设备管理层)
4. [tantan_monitor.py — 消息监控](#4-tantan_monitorpy--消息监控)
5. [tantan_sender.py — 消息发送](#5-tantan_senderpy--消息发送)
6. [tantan_deep_sync.py — 历史同步](#6-tantan_deep_syncpy--历史同步)
7. [config.py — 配置变更](#7-configpy--配置变更)
8. [orchestrator.py — 编排器增强](#8-orchestratorpy--编排器增强)
9. [tg_bot.py — TG Bot 增强](#9-tg_botpy--tg-bot-增强)
10. [contacts_db.py — 联系人数据库](#10-contacts_dbpy--联系人数据库)
11. [数据流图](#11-数据流图)
12. [UI 元素定位策略](#12-ui-元素定位策略)
13. [错误处理与降级](#13-错误处理与降级)
14. [测试方案](#14-测试方案)
15. [已知限制与风险](#15-已知限制与风险)

---

## 1. 架构概览

### 1.1 现有系统

当前系统通过 Chrome DevTools Protocol (CDP) 自动化 Instagram 网页版：

```
orchestrator.py
  ├── polling_loop()     → ig_monitor.check_for_new() → CDP → IG Web
  ├── reply_consumer()   → ig_sender.reply_to()       → CDP → IG Web
  └── relationship_loop() → 关系维护 → TG 提醒
```

关键模块依赖链：
- `cdp_core.py` → WebSocket → Chrome (端口 9222)
- `ig_monitor.py` → cdp_core → JS 注入抓取 DOM
- `ig_sender.py` → cdp_core → JS 注入点击/输入
- `ig_deep_sync.py` → cdp_core → JS 注入滚动/解析

### 1.2 Tantan 接入架构

探探没有网页版，需要通过 Android 模拟器 + uiautomator2 实现：

```
orchestrator.py (增强)
  ├── polling_loop()        → ig_monitor  → CDP     → Chrome → IG Web
  ├── tantan_polling_loop() → tantan_monitor → u2   → 模拟器 → 探探 App
  ├── reply_consumer()      → 路由到 ig_sender 或 tantan_sender
  └── relationship_loop()   → 自动包含 tantan 联系人
```

### 1.3 模块对照表

| 职责 | IG 模块 | Tantan 模块 | 底层技术 |
|------|---------|------------|---------|
| 设备/浏览器管理 | `cdp_core.py` | `tantan_core.py` | uiautomator2 |
| 消息监控 | `ig_monitor.py` | `tantan_monitor.py` | UI 树解析 |
| 消息发送 | `ig_sender.py` | `tantan_sender.py` | UI 自动化 |
| 历史同步 | `ig_deep_sync.py` | `tantan_deep_sync.py` | 滚动+解析 |

### 1.4 与 INTERFACE_DESIGN.md 的关系

`INTERFACE_DESIGN.md` 定义了抽象接口（ABC），Tantan 模块在概念上实现这些接口：

| ABC | Tantan 实现 |
|-----|------------|
| `BrowserAutomation` | `tantan_core.py` (设备管理 = "浏览器"管理) |
| `PlatformMonitor` | `tantan_monitor.py` |
| `PlatformSender` | `tantan_sender.py` |
| `MessageSyncer` | `tantan_deep_sync.py` |

**注意：** 当前阶段采用函数式风格（与现有 IG 模块一致），不正式继承 ABC。未来重构到阶段 2 时再统一为类。

---

## 2. 环境与依赖

### 2.1 硬件要求

- Apple Silicon Mac (M1/M2/M3)
- 至少 16GB 内存（模拟器 + Chrome 同时运行）

### 2.2 软件前置

| 软件 | 用途 | 安装方式 |
|------|------|---------|
| Android Studio | 创建 ARM64 AVD 模拟器 | 官网下载 |
| ADB | Android Debug Bridge | 随 Android Studio 安装 |
| 探探 APK | 目标 App | `adb install tantan.apk` |
| uiautomator2 | Python UI 自动化库 | `pip install uiautomator2` |

### 2.3 模拟器配置

```bash
# 创建 AVD（Android Studio → Device Manager）
# 选择: Pixel 6, API 33 (Android 13), ARM64 镜像
# 内存: 2048MB, 存储: 4096MB

# 启动模拟器
emulator -avd Pixel_6_API_33

# 验证 ADB 连接
adb devices
# 输出应包含: emulator-5554  device

# 安装探探
adb install tantan.apk

# 初始化 uiautomator2（在设备上安装 ATX agent）
python -m uiautomator2 init
```

### 2.4 Python 依赖

`requirements.txt` 新增一行：

```
uiautomator2>=3.0
```

### 2.5 环境变量

`.env` 新增：

```bash
# Tantan 配置
TANTAN_ENABLED=false          # 是否启用探探监控
TANTAN_DEVICE_ID=emulator-5554  # ADB 设备 ID
TANTAN_CHECK_INTERVAL=300     # 轮询间隔（秒）
TANTAN_DEEP_SYNC_ENABLED=true # 是否启用深度同步
```

---

## 3. tantan_core.py — 设备管理层

**文件:** `tantan_core.py` (新建, ~200 行)
**职责:** uiautomator2 设备连接、App 生命周期管理、UI 操作原语
**对标:** `cdp_core.py` (Chrome/CDP 管理)

### 3.1 核心设计

```
cdp_core.py 的角色:                    tantan_core.py 的角色:
┌────────────────────┐                ┌────────────────────┐
│ ensure_chrome()    │  ←对应→        │ ensure_device()    │
│ connect()          │  ←对应→        │ connect()          │
│ nav(ws, url)       │  ←对应→        │ launch_tantan(d)   │
│ js(ws, code)       │  ←对应→        │ find_element(d)    │
│ screenshot(ws)     │  ←对应→        │ screenshot(d)      │
│ check_login(ws)    │  ←对应→        │ check_login(d)     │
│ acquire_lock()     │  ←对应→        │ acquire_lock()     │
│ release_lock()     │  ←对应→        │ release_lock()     │
└────────────────────┘                └────────────────────┘
```

### 3.2 函数签名与行为

#### `ensure_device() -> bool`

检查模拟器和 ADB 连接状态。

```python
async def ensure_device() -> bool:
    """确保 Android 模拟器运行且 ADB 连接正常。

    检查步骤:
    1. 运行 `adb devices` 获取设备列表
    2. 检查 CONFIG["tantan_device_id"] 是否在列表中
    3. 状态必须是 "device" (不是 "offline" 或 "unauthorized")

    返回: True = 设备就绪, False = 设备不可用

    注意: 不会自动启动模拟器（需手动启动），只做检测。
    """
```

**实现细节:**
- 使用 `asyncio.create_subprocess_exec` 运行 `adb devices`
- 解析输出中的设备 ID 和状态
- 超时 5 秒

#### `connect() -> u2.Device`

建立 uiautomator2 连接。

```python
async def connect() -> u2.Device:
    """连接到 Android 设备并返回 u2.Device 对象。

    步骤:
    1. u2.connect(CONFIG["tantan_device_id"])
    2. 验证连接 (device.info 不为空)
    3. 设置全局超时 (device.implicitly_wait = 10)

    返回: u2.Device 实例
    异常: ConnectionError 如果连接失败

    注意: u2.connect() 是同步的，在 asyncio 中需要
          使用 loop.run_in_executor() 包装。
    """
```

**关键实现:**
```python
# uiautomator2 是同步库，需要在线程池中执行
loop = asyncio.get_event_loop()
device = await loop.run_in_executor(None, lambda: u2.connect(device_id))
```

#### `launch_tantan(device) -> None`

启动探探 App 并等待主界面加载。

```python
async def launch_tantan(device) -> None:
    """启动探探 App，确保在前台。

    步骤:
    1. 检查当前前台 App 是否已经是探探
       - device.app_current()["package"] == CONFIG["tantan_package"]
    2. 如果不是，启动探探:
       - device.app_start(CONFIG["tantan_package"])
    3. 等待主界面加载 (最多 15 秒):
       - 等待底部 Tab 栏出现
       - 或等待特定 Activity 出现

    异常: TimeoutError 如果 15 秒内未加载

    包名: com.p1.mobile.putong
    """
```

#### `screenshot(device, path=None) -> str`

截图保存。

```python
async def screenshot(device, path=None) -> str:
    """截取设备屏幕截图。

    参数:
      device: u2.Device 实例
      path: 保存路径。None 时自动生成:
            screenshots/tantan_{timestamp}.png

    返回: 截图文件路径

    实现: device.screenshot() 返回 PIL.Image，
          调用 image.save(path) 保存。
    """
```

#### `check_login(device) -> bool`

检查探探登录状态。

```python
async def check_login(device) -> bool:
    """检查探探是否已登录。

    判断逻辑:
    - 如果页面包含"登录"/"手机号"等文本 → 未登录
    - 如果页面包含底部导航栏 (消息/附近/我) → 已登录
    - 使用 device.dump_hierarchy() 获取 UI 树

    返回: True = 已登录, False = 需要登录
    """
```

#### `acquire_lock() / release_lock()`

串行化设备操作。

```python
# 模块级 asyncio.Lock，防止多个协程同时操作设备
_device_lock = asyncio.Lock()

async def acquire_lock():
    """获取设备独占锁。等同于 cdp_core.acquire_lock()。

    所有需要操作设备 UI 的流程（监控、发送、同步）
    都必须先获取锁，用完释放。
    """
    await _device_lock.acquire()

def release_lock():
    """释放设备独占锁。"""
    _device_lock.release()
```

#### UI 操作原语

```python
async def find_element(device, timeout=10, **kwargs):
    """封装 u2 元素查找，带重试和超时。

    参数:
      device: u2.Device
      timeout: 最大等待秒数
      **kwargs: 传递给 device() 的定位参数，如:
        text="消息"
        resourceId="com.p1.mobile.putong:id/xxx"
        className="android.widget.TextView"
        description="..."

    返回: UiObject 如果找到
    异常: UiObjectNotFoundError 如果超时

    示例:
      el = await find_element(device, text="消息", timeout=5)
    """

async def safe_click(device, element) -> bool:
    """安全点击元素。

    步骤:
    1. 检查元素是否存在 (element.exists)
    2. 点击 (element.click())
    3. 等待 0.5 秒让 UI 响应
    4. 如果点击失败，截图保存

    返回: True = 点击成功, False = 失败
    """

async def swipe_up(device, duration=0.5) -> None:
    """向上滑动屏幕。

    使用 device.swipe_ext("up", scale=0.7)
    或 device.swipe(0.5, 0.7, 0.5, 0.3)
    """

async def dump_hierarchy(device) -> str:
    """获取当前 UI 树 XML。

    封装 device.dump_hierarchy()，在线程池中执行。
    返回 XML 字符串。
    """
```

### 3.3 u2 同步→异步适配模式

uiautomator2 是同步库，所有操作需要在 executor 中运行：

```python
import asyncio
import functools

async def _run_sync(func, *args, **kwargs):
    """在线程池中运行同步函数。"""
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(
        None, functools.partial(func, *args, **kwargs)
    )

# 使用示例:
async def connect():
    device = await _run_sync(u2.connect, CONFIG["tantan_device_id"])
    return device

async def screenshot(device, path=None):
    img = await _run_sync(device.screenshot)
    # ...
```

### 3.4 与 cdp_core.py 的关键差异

| 方面 | cdp_core.py | tantan_core.py |
|------|-------------|----------------|
| 连接方式 | WebSocket (异步) | USB/ADB (同步，需 executor) |
| 页面导航 | URL 导航 | App 启动 + Tab 切换 |
| 元素交互 | JS 注入 | uiautomator2 XPath/resourceId |
| 文本输入 | `Input.insertText` | `device.send_keys()` / `set_text()` |
| 截图 | CDP Base64 → 文件 | PIL.Image → 文件 |
| 弹窗处理 | JS dismiss | 探探较少弹窗，按需处理 |

---

## 4. tantan_monitor.py — 消息监控

**文件:** `tantan_monitor.py` (新建, ~250 行)
**职责:** 监控探探消息列表，检测新消息
**对标:** `ig_monitor.py`

### 4.1 核心流程

```
check_for_new()
  │
  ├── 1. acquire_lock()
  ├── 2. ensure_device()
  ├── 3. connect()
  ├── 4. launch_tantan()
  ├── 5. check_login()
  ├── 6. navigate_to_messages()   ← 点击底部"消息" Tab
  ├── 7. scrape_inbox()           ← dump UI 树 → 解析
  ├── 8. load_last_state()
  ├── 9. detect_new_messages()    ← diff 比对
  ├── 10. save_state()
  ├── 11. record_to_db()          ← contacts_db.add_message()
  └── 12. release_lock()
```

### 4.2 函数签名与行为

#### `navigate_to_messages(device) -> bool`

```python
async def navigate_to_messages(device) -> bool:
    """导航到探探消息列表页面。

    策略:
    1. 查找底部 Tab 栏中的"消息"按钮
       - 优先用 resourceId
       - 备选用 text="消息"
    2. 点击
    3. 等待消息列表加载 (RecyclerView 出现)

    返回: True = 导航成功, False = 失败
    """
```

#### `scrape_inbox(device) -> list[dict]`

```python
async def scrape_inbox(device) -> list[dict]:
    """抓取消息列表中的所有可见对话。

    步骤:
    1. 获取 UI 树: device.dump_hierarchy()
    2. 解析 XML，找到消息列表容器 (RecyclerView)
    3. 遍历每个列表项 (ViewGroup)，提取:
       - display_name: 联系人名称 (第一个主文本 TextView)
       - last_message: 最后消息预览 (第二个 TextView)
       - relative_time: 时间文本 (右侧小字 TextView)
       - has_unread: 是否有未读标记 (红点/数字 badge)
       - snippet_sender: "them" (探探消息列表不区分方向，默认 "them")

    返回: [
        {
            "display_name": "小美",
            "last_message": "你好呀~",
            "snippet_sender": "them",
            "relative_time": "5分钟前",
            "thread_url": "小美",  # Tantan 用 display_name 作标识
            "has_unread": True,
        },
        ...
    ]

    XML 解析示例:
    <android.support.v7.widget.RecyclerView>
      <android.view.ViewGroup index="0">
        <android.widget.ImageView ... />  ← 头像
        <android.widget.TextView text="小美" />  ← 名称
        <android.widget.TextView text="你好呀~" />  ← 消息
        <android.widget.TextView text="5分钟前" />  ← 时间
        <android.view.View ... />  ← 未读红点 (可能不存在)
      </android.view.ViewGroup>
      ...
    </android.support.v7.widget.RecyclerView>

    注意: 以上 XML 结构是推测的，需要实际 dump 确认。
          resourceId 是最稳定的定位方式。
    """
```

**XML 解析实现:**
```python
import xml.etree.ElementTree as ET

def _parse_inbox_xml(xml_str: str) -> list[dict]:
    """解析 UI 树 XML，提取消息列表项。

    策略优先级:
    1. 按 resourceId 定位 (最稳定)
    2. 按 className + parent 层级关系
    3. 按 text 内容模式匹配 (兜底)

    时间文本识别正则:
    r'^(\d+分钟前|\d+小时前|昨天|前天|\d+天前|刚刚)$'
    """
```

#### `detect_new_messages(current, last_state) -> list[dict]`

```python
async def detect_new_messages(current: list[dict], last_state: dict) -> list[dict]:
    """对比检测新消息。

    逻辑与 ig_monitor.detect_new_messages() 完全一致:
    - 用 display_name (= thread_url) 作为主键
    - 新对话 (display_name 不在 last_state 中)
    - 消息变化 (last_message 不同)
    - 只返回 snippet_sender == "them" 的消息

    区别:
    - 探探消息列表默认 snippet_sender = "them"
      (列表不像 IG 那样有 "你：" 前缀)
    - 通过 has_unread 辅助判断是否是对方发的新消息

    返回: [{"display_name": ..., "last_message": ..., "type": "new_message"}]
    """
```

#### `check_for_new() -> dict`

```python
async def check_for_new() -> dict:
    """完整检查周期。

    返回与 ig_monitor.check_for_new() 相同格式:
    {
        "new_messages": [...],
        "login_ok": True/False,
        "error": None/str
    }

    完整流程:
    1. acquire_lock()
    2. ensure_device() → 设备不可用则 error
    3. connect() → 连接失败则 error
    4. launch_tantan()
    5. check_login() → 未登录则 error + 截图
    6. navigate_to_messages()
    7. scrape_inbox()
    8. load_last_state() → 从 tantan_last_state.json
    9. detect_new_messages()
    10. save_state() → 保存到 tantan_last_state.json
    11. 记录新消息到 contacts_db (platform="tantan")
    12. release_lock()
    """
```

### 4.3 状态文件

**文件:** `tantan_last_state.json` (与 IG 的 `last_state.json` 分开)

格式与 IG 完全相同:
```json
{
  "conversations": {
    "小美": {
      "display_name": "小美",
      "last_message": "你好呀~",
      "snippet_sender": "them",
      "relative_time": "5分钟前",
      "seen_at": "2026-02-12T10:30:00"
    }
  },
  "checked_at": "2026-02-12T10:30:00"
}
```

### 4.4 与 ig_monitor.py 的关键差异

| 方面 | ig_monitor.py | tantan_monitor.py |
|------|---------------|-------------------|
| 数据获取 | JS 注入 DOM | uiautomator2 dump XML |
| 解析方式 | JSON.parse() | xml.etree.ElementTree |
| snippet_sender | "me"/"them" (有 "你：" 前缀) | 默认 "them" (用 unread 辅助) |
| 滚动加载 | JS scrollTop | device.swipe |
| 线程安全 | CDP Lock | Device Lock |
| 状态文件 | last_state.json | tantan_last_state.json |

---

## 5. tantan_sender.py — 消息发送

**文件:** `tantan_sender.py` (新建, ~180 行)
**职责:** 在探探中发送消息
**对标:** `ig_sender.py`

### 5.1 核心流程

```
reply_to(contact_name, message)
  │
  ├── 1. acquire_lock()
  ├── 2. connect() + launch_tantan()
  ├── 3. navigate_to_messages()
  ├── 4. find_and_click_contact()  ← 在列表中找到并点击
  ├── 5. wait_for_chat_page()      ← 等待聊天页面加载
  ├── 6. send_message()            ← 输入 + 发送
  ├── 7. verify_sent()             ← 验证发送成功
  ├── 8. go_back_to_messages()     ← 返回消息列表
  ├── 9. contacts_db.add_message() ← 记录
  └── 10. release_lock()
```

### 5.2 函数签名与行为

#### `find_and_click_contact(device, name) -> dict`

```python
async def find_and_click_contact(device, name: str) -> dict:
    """在消息列表中查找并点击联系人。

    策略:
    1. dump UI 树，搜索 text == name 的 TextView
    2. 精确匹配 → 点击其父 ViewGroup
    3. 模糊匹配 → text.contains(name)
    4. 如果不在当前可见区域，向下滚动 (最多 5 次)
    5. 仍找不到 → 返回失败 + 可见联系人列表

    返回:
    {
        "success": True/False,
        "matched_name": "小美",     # 实际匹配到的名字
        "partial": False,           # 是否模糊匹配
        "available_contacts": [...]  # 失败时返回可见联系人
    }
    """
```

#### `send_message(device, message) -> dict`

```python
async def send_message(device, message: str) -> dict:
    """在当前聊天页面发送消息。

    步骤:
    1. 找到输入框 (EditText / resourceId)
    2. 点击输入框激活
    3. 输入文本:
       - 方案 A: device(resourceId=...).set_text(message)
       - 方案 B: device.send_keys(message)
       - 方案 C: 逐字符 device.send_keys() (处理中文)
    4. 找到发送按钮 (通常是 text="发送" 或图标按钮)
    5. 点击发送
    6. 等待 1-2 秒

    返回:
    {
        "success": True/False,
        "error": "..."  # 失败原因
    }

    中文输入注意:
    - uiautomator2 的 set_text() 直接设置文本，支持中文
    - send_keys() 通过模拟键盘输入，可能有 IME 问题
    - 优先用 set_text()，不行再试 send_keys()
    """
```

#### `verify_sent(device, message) -> bool`

```python
async def verify_sent(device, message: str) -> bool:
    """验证消息是否发送成功。

    检查方式:
    1. dump 聊天页面 UI 树
    2. 查找包含 message 文本的消息气泡
    3. 检查是否在最后一条位置
    4. 检查是否有发送失败标记 (红色感叹号)

    返回: True = 确认发送成功
    """
```

#### `reply_to(contact_name, message) -> dict`

```python
async def reply_to(contact_name: str, message: str) -> dict:
    """完整回复流程。

    返回与 ig_sender.reply_to() 相同格式:
    {
        "success": True/False,
        "contact": "小美",
        "message": "你好",
        "error": "...",
        "screenshot": "screenshots/tantan_xxx.png",
        "available_contacts": [...]  # 找不到联系人时
    }
    """
```

### 5.3 与 ig_sender.py 的关键差异

| 方面 | ig_sender.py | tantan_sender.py |
|------|-------------|------------------|
| 联系人查找 | JS 遍历 span | XML 搜索 TextView |
| 文本输入 | CDP Input.insertText | u2 set_text/send_keys |
| 发送触发 | Enter 键 | 点击发送按钮 |
| 备用方案 | 通过用户主页发送 | 无 (只能从消息列表) |
| 发送确认 | 截图 | dump UI + 截图 |

---

## 6. tantan_deep_sync.py — 历史同步

**文件:** `tantan_deep_sync.py` (新建, ~300 行)
**职责:** 深度同步探探聊天历史
**对标:** `ig_deep_sync.py`

### 6.1 核心流程

```
sync_conversation(device, display_name)
  │
  ├── 1. click_conversation()      ← 进入聊天页面
  ├── 2. parse_chat_messages()     ← 解析当前可见消息
  ├── 3. fingerprint_check()       ← 与已知消息比对
  ├── 4. scroll_up()               ← 加载更多历史
  ├── 5. 重复 2-4 直到:
  │      - 遇到已知消息 (breakpoint)
  │      - 无法继续滚动 (到顶)
  │      - 达到最大滚动次数
  ├── 6. store_messages()          ← 批量写入 contacts_db
  └── 7. go_back_to_messages()     ← 返回消息列表
```

### 6.2 函数签名与行为

#### `parse_chat_messages(device) -> list[dict]`

```python
async def parse_chat_messages(device) -> list[dict]:
    """解析当前聊天页面中可见的所有消息。

    步骤:
    1. dump UI 树
    2. 找到聊天消息列表容器
    3. 遍历消息气泡，提取:
       - sender: "me" / "them"
       - content: 消息文本
       - type: "text" / "media"
       - time_raw: 时间文本 (如果有)

    发送者判断策略 (关键难点):
    - 方案 A: 气泡位置 — 右侧 = me, 左侧 = them
      - 通过 bounds 属性计算: bounds="[x1,y1][x2,y2]"
      - 屏幕宽度的中点为分界线
    - 方案 B: 气泡颜色/样式 — 不同 resourceId 区分
    - 方案 C: 头像 — 有头像的是对方

    返回: [
        {"sender": "them", "content": "你好", "type": "text", "time_raw": "10:30"},
        {"sender": "me", "content": "你也好", "type": "text", "time_raw": ""},
        ...
    ]

    过滤规则:
    - 跳过日期分隔线 (如 "2026年2月12日")
    - 跳过系统消息 (如 "你们已成功匹配")
    - [图片] / [语音] / [视频] 等媒体消息用占位文本
    """
```

**bounds 解析示例:**
```python
def _parse_bounds(bounds_str: str) -> tuple:
    """解析 '[x1,y1][x2,y2]' 格式。

    返回: (x1, y1, x2, y2)
    """
    import re
    nums = re.findall(r'\d+', bounds_str)
    return tuple(int(n) for n in nums)

def _is_my_message(bounds_str: str, screen_width: int) -> bool:
    """根据气泡位置判断是否是自己发的消息。

    如果气泡中心 X > 屏幕宽度/2 → 自己发的
    """
    x1, y1, x2, y2 = _parse_bounds(bounds_str)
    center_x = (x1 + x2) / 2
    return center_x > screen_width / 2
```

#### `scroll_up(device) -> bool`

```python
async def scroll_up(device) -> bool:
    """向上滑动聊天页面加载历史消息。

    使用:
      device.swipe(
          fx=0.5, fy=0.3,  # 从屏幕上方 30% 处
          tx=0.5, ty=0.7,  # 滑动到 70% 处
          duration=0.3
      )

    返回: True = 滑动成功 (页面有变化), False = 已到顶部

    判断到顶方式:
    1. 滑动前后 dump UI 树
    2. 比较首条消息是否变化
    3. 连续 2 次无变化 → 认为到顶
    """
```

#### `sync_conversation(device, display_name, ...) -> dict`

```python
async def sync_conversation(
    device,
    display_name: str,
    max_scrolls: int = None,
    max_messages: int = 200,
    timeout: int = None,
) -> dict:
    """深度同步单个对话。

    逻辑与 ig_deep_sync.sync_conversation() 完全对应:
    1. 点击进入对话
    2. 循环: 解析 → 指纹检查 → 滚动
    3. 遇到 breakpoint (已知消息) 即停止
    4. 反转消息顺序 (从旧到新)
    5. 批量写入 contacts_db
    6. 返回消息列表

    返回:
    {
        "success": True/False,
        "new_messages": 15,
        "total_scraped": 20,
        "found_breakpoint": True,
        "error": None
    }
    """
```

### 6.3 指纹去重

复用 `contacts_db.message_fingerprint()`:

```python
# contacts_db.py 中的指纹算法:
def message_fingerprint(sender, content, timestamp_iso):
    ts_bucket = timestamp_iso[:16]  # 分钟级
    raw = f"{sender}|{content.strip()}|{ts_bucket}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]
```

Tantan 的时间戳问题:
- 聊天页面的时间不是 ISO 格式，而是 "10:30" 或 "昨天 10:30"
- 需要转换为 ISO 格式，或使用 `datetime.now().isoformat()` 作为近似值
- 这与 ig_deep_sync 的 `time_raw` 处理一致

### 6.4 与 ig_deep_sync.py 的关键差异

| 方面 | ig_deep_sync.py | tantan_deep_sync.py |
|------|-----------------|---------------------|
| 消息解析 | JS DOM 遍历 | XML 节点遍历 |
| 发送者判断 | 头像 + 气泡 X 位置 | bounds X 位置 + 头像 |
| 滚动方向 | scrollBy(0, -500) (CSS 反转) | swipe(上滑) |
| 返回列表 | `cdp_core.nav(inbox_url)` | 点击返回按钮 |
| 日期解析 | 从 DOM span 提取 | 从 XML TextView 提取 |

---

## 7. config.py — 配置变更

**文件:** `config.py` (修改)
**变更量:** +15 行

### 7.1 新增配置项

在 `CONFIG` 字典中追加:

```python
# Tantan 配置
"tantan_enabled": os.getenv("TANTAN_ENABLED", "false").lower() == "true",
"tantan_device_id": os.getenv("TANTAN_DEVICE_ID", "emulator-5554"),
"tantan_package": "com.p1.mobile.putong",
"tantan_check_interval": int(os.getenv("TANTAN_CHECK_INTERVAL", "300")),
"tantan_deep_sync_enabled": os.getenv("TANTAN_DEEP_SYNC_ENABLED", "true").lower() == "true",
"tantan_last_state_path": str(Path(__file__).parent / "tantan_last_state.json"),
"tantan_deep_sync_max_scrolls": 5,
"tantan_deep_sync_max_per_poll": 2,
"tantan_deep_sync_scroll_wait_min": 2.0,
"tantan_deep_sync_scroll_wait_max": 4.0,
"tantan_deep_sync_between_chats_min": 8,
"tantan_deep_sync_between_chats_max": 15,
```

### 7.2 插入位置

在 `"screenshot_dir"` 之前，`"last_state_path"` 之后。

### 7.3 配置项说明

| 配置项 | 类型 | 默认值 | 说明 |
|--------|------|--------|------|
| `tantan_enabled` | bool | `false` | 总开关，关闭时不启动任何 Tantan 相关任务 |
| `tantan_device_id` | str | `emulator-5554` | ADB 设备 ID，可通过 `adb devices` 查看 |
| `tantan_package` | str | `com.p1.mobile.putong` | 探探 App 包名 (固定值) |
| `tantan_check_interval` | int | `300` | 轮询间隔秒数 (5分钟) |
| `tantan_deep_sync_enabled` | bool | `true` | 是否在检测到新消息后深度同步 |
| `tantan_last_state_path` | str | `tantan_last_state.json` | 消息列表状态快照路径 |
| `tantan_deep_sync_max_scrolls` | int | `5` | 单次同步最大滚动次数 |
| `tantan_deep_sync_max_per_poll` | int | `2` | 每次轮询最多深度同步几个对话 |

---

## 8. orchestrator.py — 编排器增强

**文件:** `orchestrator.py` (修改)
**变更量:** ~40 行

### 8.1 新增导入

```python
# 在文件头部导入区追加:
if CONFIG.get("tantan_enabled"):
    import tantan_core
    import tantan_monitor
    import tantan_sender
    import tantan_deep_sync  # 如果 deep_sync 启用
```

使用条件导入避免未安装 uiautomator2 时报错。

### 8.2 新增 `tantan_polling_loop()`

```python
async def tantan_polling_loop(tg_app):
    """Tantan 消息监控轮询循环。

    与 polling_loop() 并行运行，逻辑结构相同:
    1. check_for_new() 检查新消息
    2. 对每条新消息:
       a. 获取聊天历史
       b. AI 生成回复建议
       c. TG 通知 (带平台标识 "[探探]")
    3. 如果有新消息且 deep_sync 启用:
       a. 深度同步变更的对话
    4. 等待 tantan_check_interval ± 30% jitter
    5. 错误退避: 连续错误时加长间隔
    """
    tantan_error_count = 0
    while _running:
        try:
            result = await tantan_monitor.check_for_new()

            if result.get("error"):
                tantan_error_count += 1
                logger.error(f"Tantan poll error ({tantan_error_count}): {result['error']}")
            elif not result.get("login_ok"):
                await tg_app.bot.send_message(
                    CONFIG["tg_chat_id"], "⚠️ 探探未登录，请在模拟器中登录"
                )
            else:
                tantan_error_count = 0
                new_messages = result.get("new_messages", [])

                # Deep sync
                if new_messages and CONFIG.get("tantan_deep_sync_enabled"):
                    # ... 同步逻辑，类似 poll_once 中的 deep sync
                    pass

                for msg in new_messages:
                    contact_name = msg["display_name"]
                    incoming = msg["last_message"]

                    history = contacts_db.get_messages(contact_name, limit=10)
                    contact_info = contacts_db.get_contact(contact_name)
                    stage = contact_info.get("relationship_stage", "") if contact_info else ""
                    suggestions = await ai_suggest.get_suggestions(
                        contact_name, incoming, history, contact_info,
                        relationship_stage=stage,
                    )
                    # 关键: platform="tantan" 参数
                    await tg_bot.notify_new_message(
                        tg_app, contact_name, incoming, suggestions,
                        platform="tantan"
                    )
                    logger.info(f"[Tantan] New message from {contact_name}: {incoming[:30]}...")

        except Exception as e:
            tantan_error_count += 1
            logger.exception(f"Tantan poll exception ({tantan_error_count}): {e}")

        # 等待间隔 (与 IG 逻辑相同)
        base = CONFIG["tantan_check_interval"]
        jitter = random.uniform(0.7, 1.3)
        if tantan_error_count >= CONFIG["max_retries"]:
            wait = 120
        elif tantan_error_count > 0:
            wait = CONFIG["retry_delay"]
        else:
            wait = base * jitter
        await asyncio.sleep(wait)
```

### 8.3 增强 `reply_consumer()`

```python
async def reply_consumer(tg_app):
    """增强版: 根据 platform 路由到正确的发送器。"""
    while _running:
        try:
            request = await asyncio.wait_for(tg_bot.reply_queue.get(), timeout=1.0)
        except asyncio.TimeoutError:
            continue

        contact = request["contact"]
        message = request["message"]
        chat_id = request.get("chat_id", CONFIG["tg_chat_id"])
        platform = request.get("platform", "instagram")  # 新增

        logger.info(f"[{platform}] Sending reply to {contact}: {message[:30]}...")

        # 路由到正确平台
        if platform == "tantan" and CONFIG.get("tantan_enabled"):
            result = await tantan_sender.reply_to(contact, message)
        else:
            result = await ig_sender.reply_to(contact, message)

        # 通知逻辑不变
        if result.get("success"):
            await tg_app.bot.send_message(chat_id, f"✅ 已发送给 {contact}: {message}")
        else:
            error = result.get("error", "未知错误")
            text = f"❌ 发送失败: {error}"
            if "available_contacts" in result:
                text += f"\n可用联系人: {', '.join(result['available_contacts'][:5])}"
            await tg_app.bot.send_message(chat_id, text)
```

### 8.4 修改 `main()`

```python
async def main():
    # ... 现有初始化代码不变 ...

    # 在 asyncio.gather 中增加 tantan 任务
    tasks = [
        polling_loop(tg_app),
        reply_consumer(tg_app),
        relationship_loop(tg_app),
    ]
    if CONFIG.get("tantan_enabled"):
        tasks.append(tantan_polling_loop(tg_app))
        logger.info("Tantan monitoring enabled")

    await asyncio.gather(*tasks, return_exceptions=True)
```

### 8.5 启动日志增强

```python
# 在 main() 的日志区域追加:
if CONFIG.get("tantan_enabled"):
    logger.info(f"Tantan device: {CONFIG['tantan_device_id']}")
    logger.info(f"Tantan poll interval: {CONFIG['tantan_check_interval']}s")
```

---

## 9. tg_bot.py — TG Bot 增强

**文件:** `tg_bot.py` (修改)
**变更量:** ~20 行

### 9.1 `notify_new_message()` 增加 platform 参数

```python
# 修改前:
async def notify_new_message(app, contact_name, message, suggestions=None):
    safe_name = _escape_md(contact_name)
    safe_msg = _escape_md(message)
    text = f"📨 *IG 新消息*\n来自: *{safe_name}*\n内容: {safe_msg}\n"

# 修改后:
async def notify_new_message(app, contact_name, message, suggestions=None, platform="instagram"):
    safe_name = _escape_md(contact_name)
    safe_msg = _escape_md(message)

    # 平台标识
    if platform == "tantan":
        platform_emoji = "💛"
        platform_label = "探探"
    else:
        platform_emoji = "📸"
        platform_label = "IG"

    text = f"{platform_emoji} *{platform_label} 新消息*\n来自: *{safe_name}*\n内容: {safe_msg}\n"
```

### 9.2 回调数据携带 platform

```python
# 在 notify_new_message() 中，生成回调按钮时:

# 修改前:
cid = _make_callback_id({"action": "reply", "contact": contact_name, "message": s})

# 修改后:
cid = _make_callback_id({
    "action": "reply",
    "contact": contact_name,
    "message": s,
    "platform": platform,  # 新增
})

# 自定义回复按钮也要携带:
custom_cid = _make_callback_id({
    "action": "custom",
    "contact": contact_name,
    "platform": platform,  # 新增
})
```

### 9.3 回调处理中传递 platform

```python
# handle_callback() 中 "reply" action:
# 修改前:
await reply_queue.put({
    "contact": data["contact"],
    "message": data["message"],
    "message_id": query.message.message_id,
    "chat_id": query.message.chat_id
})

# 修改后:
await reply_queue.put({
    "contact": data["contact"],
    "message": data["message"],
    "message_id": query.message.message_id,
    "chat_id": query.message.chat_id,
    "platform": data.get("platform", "instagram"),  # 新增
})
```

### 9.4 自定义回复也要传递 platform

```python
# handle_callback() 中 "custom" action:
# 修改前:
_pending_custom_reply[str(query.message.chat_id)] = data["contact"]

# 修改后: 保存 platform 信息
_pending_custom_reply[str(query.message.chat_id)] = {
    "contact": data["contact"],
    "platform": data.get("platform", "instagram"),
}

# handle_text() 中对应修改:
# 修改前:
contact = _pending_custom_reply.pop(chat_id)

# 修改后:
pending = _pending_custom_reply.pop(chat_id)
if isinstance(pending, dict):
    contact = pending["contact"]
    platform = pending.get("platform", "instagram")
else:
    # 向后兼容旧格式
    contact = pending
    platform = "instagram"

await reply_queue.put({
    "contact": contact,
    "message": message,
    "chat_id": update.effective_chat.id,
    "platform": platform,  # 新增
})
```

### 9.5 proactive_send 也要传递 platform

```python
# handle_callback() 中 "proactive_send" action:
await reply_queue.put({
    "contact": data["contact"],
    "message": data["message"],
    "message_id": query.message.message_id,
    "chat_id": query.message.chat_id,
    "platform": data.get("platform", "instagram"),  # 新增
})
```

### 9.6 /reply 命令支持平台选择

```python
# cmd_reply() 支持 /reply tantan:小美 消息 格式
# 暂不实现，保持简单。后续可以通过识别联系人所在平台自动路由。
```

---

## 10. contacts_db.py — 联系人数据库

**文件:** `contacts_db.py` (修改)
**变更量:** ~5 行

### 10.1 现有支持

`contacts_db.py` 已经有 `platform` 字段:
- `_RELATIONSHIP_DEFAULTS` 中: `"platform": "instagram"`
- `add_contact()` 中: 默认 `"platform": "instagram"`
- `update_contact()` 中: 支持更新 `platform`

### 10.2 需要确认的改动

**`add_contact()` 函数签名增加 `platform` 参数:**

```python
# 现有签名:
def add_contact(ig_username, display_name=None, nickname=None, notes="", tags=None, category="friend"):

# 需要在内部设置 platform，当前是硬编码 "instagram"
# Tantan 调用方式:
contacts_db.add_contact("tantan_小美", display_name="小美")
# 然后:
contacts_db.update_contact("tantan_小美", platform="tantan")

# 或者在 add_contact 后立即 update_contact 设置 platform
```

**更简洁的方案 — 在 `add_contact()` 中支持 `platform` kwarg:**

```python
def add_contact(ig_username, display_name=None, nickname=None, notes="",
                tags=None, category="friend", platform="instagram"):
    # ... 现有代码 ...
    contact = {
        # ...
        "platform": platform,  # 使用参数而非硬编码
        # ...
    }
```

### 10.3 Tantan 联系人的 username 策略

探探 UI 不像 IG 那样展示唯一 username，只有显示名。策略:

```
ig_username (contacts_db 的主键) = display_name (用于 Tantan 联系人)
```

- Tantan 联系人的 `ig_username` 直接使用 `display_name`
- 如果有重名，加序号: `小美`, `小美_2`
- `platform` 字段区分来源: `"tantan"` vs `"instagram"`

**调用示例:**
```python
# tantan_monitor.py 中记录新消息:
contacts_db.add_message(
    display_name,      # ig_username = display_name
    display_name,      # sender = 对方名字
    last_message,
    sync_source="inbox_preview",
)

# 确保联系人存在且 platform 正确:
if not contacts_db.contact_exists(display_name):
    contacts_db.add_contact(display_name, display_name=display_name, platform="tantan")
```

---

## 11. 数据流图

### 11.1 新消息检测 → TG 通知

```
  探探 App (模拟器)
       │
       │ uiautomator2 dump_hierarchy()
       ▼
  tantan_monitor.scrape_inbox()
       │
       │ XML 解析 → list[dict]
       ▼
  tantan_monitor.detect_new_messages()
       │
       │ diff: current vs last_state
       ▼
  contacts_db.add_message(platform="tantan")
       │
       ▼
  ai_suggest.get_suggestions()
       │
       │ OpenAI API
       ▼
  tg_bot.notify_new_message(platform="tantan")
       │
       │ "💛 探探 新消息\n来自: 小美\n内容: 你好~"
       ▼
  Telegram → 用户手机
```

### 11.2 用户回复 → 探探发送

```
  Telegram (用户点击按钮)
       │
       │ callback_data: {action: "reply", platform: "tantan", ...}
       ▼
  tg_bot.handle_callback()
       │
       │ reply_queue.put({platform: "tantan", ...})
       ▼
  orchestrator.reply_consumer()
       │
       │ if platform == "tantan":
       ▼
  tantan_sender.reply_to("小美", "你也好~")
       │
       │ u2: 找联系人 → 点击 → 输入 → 发送
       ▼
  探探 App → 消息发送成功
       │
       ▼
  contacts_db.add_message(sender="me")
       │
       ▼
  tg_app.bot.send_message("✅ 已发送给 小美")
```

### 11.3 关系维护 (自动包含 Tantan)

```
  relationship_loop()
       │
       ▼
  contacts_db.get_due_contacts()
       │
       │ 查询所有 interest_level != "none" 的联系人
       │ 包括 platform="tantan" 的联系人 (自动包含)
       ▼
  对每个到期联系人:
    → ai_suggest.get_proactive_opener()
    → tg_bot.notify_proactive_reminder()
       │
       │ 用户点击发送
       ▼
  reply_queue.put({platform: contact.platform})
       │
       │ reply_consumer 路由
       ▼
  tantan_sender.reply_to() 或 ig_sender.reply_to()
```

---

## 12. UI 元素定位策略

### 12.1 定位优先级

1. **resourceId** — 最稳定，App 更新后大概率不变
2. **className + index** — 较稳定，但布局变化会影响
3. **text** — 有语言依赖，但适合通用元素
4. **XPath** — 最灵活但最脆弱

### 12.2 需要实际探查的 UI 元素

以下元素的 resourceId 需要在真机上通过 `device.dump_hierarchy()` 确认:

| 功能 | 需要的元素 | 预估 resourceId 模式 |
|------|-----------|---------------------|
| 底部 Tab | "消息" Tab | `com.p1.mobile.putong:id/tab_message` |
| 消息列表 | RecyclerView | `com.p1.mobile.putong:id/recycler_view` |
| 联系人名称 | 每行的名称 TextView | `com.p1.mobile.putong:id/name` |
| 消息预览 | 每行的预览 TextView | `com.p1.mobile.putong:id/message` |
| 时间 | 每行的时间 TextView | `com.p1.mobile.putong:id/time` |
| 未读标记 | 红点/数字 | `com.p1.mobile.putong:id/unread_badge` |
| 聊天输入框 | EditText | `com.p1.mobile.putong:id/edit_text` |
| 发送按钮 | 发送 Button | `com.p1.mobile.putong:id/btn_send` |
| 返回按钮 | 左上角箭头 | `com.p1.mobile.putong:id/back` |

**注意:** 以上 ID 是推测的占位符。实际实现时必须:
1. 启动模拟器 + 探探
2. 运行 `python -c "import uiautomator2 as u2; d=u2.connect(); print(d.dump_hierarchy())"`
3. 搜索真实 resourceId
4. 替换代码中的占位符

### 12.3 自适应定位框架

为了应对 App 更新，每个元素使用多级 fallback:

```python
# 配置化的元素定位器
TANTAN_ELEMENTS = {
    "message_tab": [
        {"resourceId": "com.p1.mobile.putong:id/tab_message"},
        {"text": "消息"},
        {"description": "消息"},
    ],
    "chat_input": [
        {"resourceId": "com.p1.mobile.putong:id/edit_text"},
        {"className": "android.widget.EditText"},
    ],
    "send_button": [
        {"resourceId": "com.p1.mobile.putong:id/btn_send"},
        {"text": "发送"},
        {"description": "发送"},
    ],
}

async def locate_element(device, element_name: str, timeout=10):
    """按优先级尝试多种定位方式。"""
    locators = TANTAN_ELEMENTS.get(element_name, [])
    for loc in locators:
        try:
            el = device(**loc)
            if el.wait(timeout=min(timeout, 3)):
                return el
        except Exception:
            continue
    raise ElementNotFoundError(f"Cannot locate: {element_name}")
```

---

## 13. 错误处理与降级

### 13.1 错误分类

| 错误类型 | 严重性 | 处理方式 |
|---------|--------|---------|
| 模拟器未启动 | 高 | 返回 error，TG 通知用户 |
| ADB 连接断开 | 高 | 重试连接 1 次，失败则 error |
| 探探未登录 | 高 | 截图 + TG 通知，等待手动登录 |
| 探探闪退 | 中 | 重新启动 App，重试 1 次 |
| UI 元素找不到 | 中 | 截图保存，跳过本次轮询 |
| 消息发送失败 | 中 | 截图 + TG 通知发送失败 |
| XML 解析失败 | 低 | 记录日志，返回空列表 |

### 13.2 截图策略

每次错误都截图保存:
```
screenshots/
  tantan_error_20260212_103000.png
  tantan_send_fail_20260212_110000.png
```

### 13.3 降级策略

- Tantan 模块完全独立于 IG 模块
- Tantan 出错不影响 IG 轮询
- `tantan_enabled=false` 时，不导入任何 Tantan 模块
- uiautomator2 未安装时，启动只会在导入时报错（被 try-except 捕获）

---

## 14. 测试方案

### 14.1 单元测试

```bash
# tantan_core 连接测试
python -c "
import uiautomator2 as u2
d = u2.connect('emulator-5554')
print(d.info)
print('Screen:', d.window_size())
"

# 探探前台检查
python -c "
import uiautomator2 as u2
d = u2.connect()
print('Current app:', d.app_current())
"

# UI 树 dump
python -c "
import uiautomator2 as u2
d = u2.connect()
xml = d.dump_hierarchy()
with open('tantan_ui_dump.xml', 'w') as f:
    f.write(xml)
print('Saved to tantan_ui_dump.xml')
"
```

### 14.2 模块级测试

```bash
# 消息列表抓取测试
python -c "
import asyncio
import tantan_monitor
result = asyncio.run(tantan_monitor.check_for_new())
print(result)
"

# 消息发送测试 (注意: 会真的发送!)
python -c "
import asyncio
import tantan_sender
result = asyncio.run(tantan_sender.reply_to('测试联系人', '测试消息'))
print(result)
"
```

### 14.3 端到端测试

1. 启动模拟器 + 探探
2. 让朋友发一条消息
3. 运行 `python orchestrator.py`
4. 检查 TG 是否收到 "💛 探探 新消息" 通知
5. 在 TG 中选择回复
6. 检查探探是否成功发送

### 14.4 Mock 测试 (无需设备)

```python
# 用 mock 替代 u2.Device 进行离线测试
class MockDevice:
    def dump_hierarchy(self):
        return open("test_data/tantan_inbox.xml").read()

    def screenshot(self):
        from PIL import Image
        return Image.new("RGB", (1080, 1920))

    def app_current(self):
        return {"package": "com.p1.mobile.putong"}
```

---

## 15. 已知限制与风险

### 15.1 技术限制

| 限制 | 影响 | 缓解措施 |
|------|------|---------|
| u2 是同步库 | 阻塞事件循环 | 所有调用通过 `run_in_executor` |
| 模拟器性能 | 轮询间隔不能太短 | 默认 300 秒，App 操作间留间隔 |
| UI 元素变化 | App 更新可能导致定位失败 | 多级 fallback + 配置化定位器 |
| 中文输入 | IME 可能干扰 | 优先 `set_text()`，备选 `send_keys()` |
| 无唯一用户 ID | 重名可能冲突 | 用 display_name 作 key，重名加序号 |

### 15.2 风险

| 风险 | 概率 | 后果 | 缓解 |
|------|------|------|------|
| 探探检测自动化 | 中 | 封号 | 加随机延迟，模拟人类操作节奏 |
| 模拟器崩溃 | 低 | Tantan 轮询暂停 | 自动检测+重连，不影响 IG |
| 并发操作设备 | 低 | UI 混乱 | asyncio.Lock 串行化 |
| 消息列表溢出 | 低 | 找不到旧联系人 | 只处理可见项 + 滚动查找 |

### 15.3 反检测措施

- 轮询间隔 300 秒 (5 分钟)，加 ±30% 随机抖动
- 每次操作间隔 1-3 秒随机等待
- 不频繁滚动 (每次 poll 最多 5 次 deep sync 滚动)
- 操作完成后回到消息列表 (正常用户行为)
- 不使用 root/Xposed 等易检测工具

---

## 附录 A: 文件清单

### 新建文件

| 文件 | 行数 | 依赖 |
|------|------|------|
| `tantan_core.py` | ~200 | uiautomator2, asyncio, config |
| `tantan_monitor.py` | ~250 | tantan_core, contacts_db, config |
| `tantan_sender.py` | ~180 | tantan_core, contacts_db, config |
| `tantan_deep_sync.py` | ~300 | tantan_core, contacts_db, config |

### 修改文件

| 文件 | 行数变更 | 变更内容 |
|------|---------|---------|
| `config.py` | +12 | Tantan 配置项 |
| `orchestrator.py` | +40 | Tantan 轮询循环、回复路由 |
| `tg_bot.py` | +20 | 平台标识、callback platform |
| `contacts_db.py` | +3 | add_contact 支持 platform 参数 |
| `requirements.txt` | +1 | uiautomator2 依赖 |

## 附录 B: 实施顺序

```
阶段 1: 基础设施
  ├── config.py          (配置项)
  ├── tantan_core.py     (设备管理)
  └── 验证: 连接模拟器成功

阶段 2: 消息监控
  ├── tantan_monitor.py  (消息列表抓取)
  ├── orchestrator.py    (tantan_polling_loop)
  └── 验证: TG 收到探探新消息通知

阶段 3: TG 集成
  ├── tg_bot.py          (平台标识 + callback platform)
  └── 验证: 通知显示 "💛 探探" 标识

阶段 4: 消息发送
  ├── tantan_sender.py   (发送消息)
  ├── orchestrator.py    (reply_consumer 路由)
  └── 验证: TG 选择回复 → 探探发送成功

阶段 5: 深度同步 (可选)
  ├── tantan_deep_sync.py
  └── 验证: 聊天历史正确同步到 contacts_db
```
