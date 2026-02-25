# SocialPulse

多平台社交消息自动化系统。通过 Chrome DevTools Protocol (CDP) 实时监控 Instagram / TikTok 私信收件箱，结合 Telegram Bot 推送通知、AI 回复建议和关系维护提醒。

## 系统架构

```
                         ┌──────────────┐
                         │   main.py    │  asyncio.run() 入口
                         └──────┬───────┘
                                │
                         ┌──────▼───────┐
                         │ orchestrator │  组合根 + 3 个并行事件循环
                         └──────┬───────┘
           ┌────────────────────┼────────────────────┐
           │                    │                     │
    ┌──────▼──────┐      ┌─────▼──────┐      ┌──────▼──────┐
    │ interfaces  │      │   models   │      │   config    │
    │  8 个 ABC   │      │ dataclass  │      │  .env 加载   │
    └──────┬──────┘      └────────────┘      └─────────────┘
           │
    ┌──────▼──────────────────────────────────────────────────────┐
    │ impl/                                                       │
    │  ├── cdp_browser.py      BrowserAutomation (CDP 封装)       │
    │  ├── cdp_base.py         CDPBasedMonitor/Sender 模板基类     │
    │  ├── contacts_db_impl.py JSONContactStore (JSON 持久化)      │
    │  ├── ai_suggest_impl.py  OpenAI 建议引擎                     │
    │  ├── relationship_impl.py 关系追踪器                         │
    │  ├── tg_bot_impl.py      Telegram 通知渠道                   │
    │  ├── tab_manager.py      多平台 Chrome 标签页管理             │
    │  ├── registry.py         平台注册表（动态注册）               │
    │  └── platforms/                                              │
    │       ├── ig/     monitor + sender + syncer + scripts        │
    │       └── tiktok/ monitor + sender + syncer + scripts        │
    └──────────────────────────────────────────────────────────────┘
           │
    ┌──────▼──────┐
    │  cdp_core   │  底层 WebSocket / CDP 协议通信
    └─────────────┘
```

### 核心设计原则

- **8 个纯 ABC 接口** (`interfaces.py`)：零实现逻辑，定义契约
- **依赖注入**：所有模块通过构造函数接收依赖，不直接跨模块 import
- **单一组合根**：`create_orchestrator()` 工厂是唯一装配点
- **平台注册表**：新平台只需实现 Monitor/Sender/Syncer 三个类并注册
- **模板方法模式**：`CDPBasedMonitor` / `CDPBasedSender` 消除平台间重复代码
- **Frozen Dataclass**：全部数据模型不可变，防止异步环境下的竞态问题

---

## 功能详解

### 1. 收件箱监控（Polling Loop）

**逻辑流程**：

```
每个平台独立循环（错位 30s 启动）
  │
  ├─ 1. acquire_lock(platform_id)          获取平台锁，防止并发
  ├─ 2. connect(platform_id)               通过 TabManager 获取专属 Tab
  ├─ 3. navigate(inbox_url)                导航到收件箱页面
  ├─ 4. check_login()                      检测登录状态（navbar 检测）
  ├─ 5. dismiss_popups()                   自动关闭通知/Cookie 弹窗
  ├─ 6. execute_js(SCRAPE_INBOX_JS)        执行 JS 抓取 DOM → JSON
  ├─ 7. 与 last_state.json 比对            检测新消息（snippet 变化 + sender=them）
  ├─ 8. deep_sync(new_conversations)       对有新消息的对话执行深度同步
  ├─ 9. notify(new_message + AI建议)       推送到 Telegram
  ├─ 10. save_state()                      原子写入状态文件
  └─ 11. release_lock()                    释放锁
```

**新消息检测算法**：
- 对比当前收件箱与上一次 `last_state.json` 的快照
- 条件：`snippet_sender == "them"` 且 `last_message` 与上次不同
- 全新联系人（不在历史状态中）标记为 `NEW_CONVERSATION`
- 已知联系人内容变化标记为 `NEW_MESSAGE`

**平台差异**：

| 平台 | 收件箱 URL | 主选择器 | 状态文件 |
|------|-----------|---------|---------|
| Instagram | `/direct/inbox/` | `div[role="listitem"]` | `last_state.json` |
| TikTok | `/messages` | `[data-e2e="chat-list-item"]` | `state/tiktok_last_state.json` |

**容错机制**：
- 正常轮询间隔 300s（±30% 随机抖动防反爬）
- 单次失败：30s 后重试
- 连续 3 次失败：退避到 120s
- 登录过期：推送 Telegram 警告

### 2. 深度消息同步（Deep Sync）

**四种同步模式**（启动时根据 `sync_state.json` 自动判定）：

| 模式 | 触发条件 | 行为 |
|------|---------|------|
| `FIRST_RUN` | 从未同步过 | 全量同步前 50 个对话，每个最多 200 条消息，分批 5 个 + 暂停 30-60s |
| `RECOVERY_DEEP` | 上次同步 ≥ 24h | 每对话最多 10 次滚动 |
| `RECOVERY_LIGHT` | 上次同步 < 24h | 每对话最多 5 次滚动 |
| `NORMAL` | 上次同步 < 30min | 无需启动同步，正常轮询 |

**同步逻辑**：

```
sync_conversation(display_name)
  │
  ├─ 1. navigate → 收件箱页面
  ├─ 2. execute_js(FIND_CONTACT_JS)      找到联系人并点击
  ├─ 3. 等待对话加载
  ├─ 4. loop:
  │     ├─ execute_js(THREAD_SCRAPE_JS)   抓取当前可见消息
  │     ├─ 去重（SHA256 指纹 vs 已知指纹集）
  │     ├─ 如果找到已存在消息 → breakpoint → 停止
  │     ├─ execute_js(SCROLL_UP_JS)        向上滚动加载更多
  │     └─ 直到 max_scrolls 或 at_top
  ├─ 5. 批量写入 contacts.json
  └─ 6. 更新 sync_state.json
```

**消息去重**：`SHA256(sender + "|" + content + "|" + timestamp_minute)[:16]` — 同一分钟内、同一人、同一内容不会重复入库。每联系人最多保留 500 条消息。

### 3. 消息发送（Reply）

**两条发送路径**：

```
路径 A — 收件箱内查找（优先）:
  navigate(inbox_url) → FIND_CONTACT_JS 精确/模糊匹配
    → 点击联系人 → FOCUS_INPUT_JS 聚焦输入框
    → Input.insertText 输入内容 → Enter 发送

路径 B — 个人主页发起（兜底）:
  navigate(profile_url) → CLICK_MESSAGE_BUTTON_JS 点击"发消息"
    → 等待对话框打开 → 聚焦输入框 → 输入 → 发送
```

**联系人匹配**：先精确匹配 `name === targetName`，再模糊匹配 `name.includes(targetName)`，失败时返回可用联系人列表。

### 4. Telegram Bot 交互

**通知类型**：

#### 新消息通知
```
📩 [IG] 用户名
消息内容...

💡 建议回复:
[1️⃣ 保守回复]  [2️⃣ 适中回复]  [3️⃣ 大胆回复]  [✍️ 自己写]
```
- 点击建议按钮 → 直接发送到对应平台
- 点击"自己写" → 等待下一条文本输入作为回复内容

#### 关系维护提醒
```
💝 该联系 用户名 了！
阶段: 🔥 暧昧期 (48h)
上次: 3天前
最后消息: "..."

🎯 开场白:
[发送 1]  [发送 2]  [发送 3]
[✍️ 自己写]  [🔄 换一组]  [⏰ 2h后提醒]  [⏭ 跳过]
```

#### Bot 命令

| 命令 | 功能 | 逻辑 |
|------|------|------|
| `/status` | 系统状态 | 读取 contacts.json 统计联系人数、消息总数、分类分布 |
| `/contacts` | 联系人列表 | 展示前 20 个联系人（名称 + 平台 + 消息数） |
| `/reply <name> <msg>` | 直接回复 | 入 reply_queue → reply_consumer 消费 → sender 发送 |
| `/mark <name> <级别>` | 标记兴趣 | 更新 contacts.json 的 interest_level（none/interested/hot） |
| `/stage <name> <阶段>` | 设置阶段 | 更新 relationship_stage + proactive_interval_hours |
| `/relationship [name]` | 关系面板 | 按兴趣分组展示，或查看单人详情 |

**回复消费循环**（`reply_consumer`）：
```
loop:
  action = notifier.get_pending_action()  ← 从 asyncio.Queue 取
  if action.type == "reply":
    platform = resolve_platform(contact)  ← 查 contacts.json 确定平台
    sender.reply_to(contact, message)     ← 调用对应平台的 sender
    notify("✅ 已发送" / "❌ 发送失败")
```

### 5. AI 建议引擎（OpenAI）

**三种 AI 功能**：

#### 回复建议
- 输入：对话历史（最近 N 条） + 来信内容 + 关系阶段
- 输出：3 条建议（保守 / 适中 / 大胆）
- Prompt 策略：根据 `relationship_stage` 调整语气和亲密度

#### 主动开场白
- 输入：联系人历史 + 关系阶段 + 时间上下文（早上/下午/晚上）
- 输出：3 条开场白（分享型 / 关联型 / 邀约型 / 互动型 / 问询型）
- 考虑因素：之前聊过什么、多久没联系、当前时间段

#### 关系分析
- 输入：聊天记录（最近 20 条）
- 输出：`interest_level`（none/interested/hot） + `relationship_stage`（new/flirting/dating）
- 首次启动时批量分析所有有消息记录的联系人

### 6. 关系管理系统

**三阶段模型**：

| 阶段 | emoji | 主动联系间隔 | 风格 |
|------|-------|------------|------|
| `new` 新认识 | 🌱 | 72 小时 | 礼貌友好 |
| `flirting` 暧昧期 | 🔥 | 48 小时 | 轻松暧昧 |
| `dating` 交往中 | 💕 | 24 小时 | 亲密自然 |

**提醒逻辑**（`relationship_loop`，每 30min 执行）：
```
for contact in all_contacts:
  if contact.interest_level != "none":
    last = max(contact.last_chat_at, contact.last_proactive_at)
    if now - last > contact.proactive_interval_hours:
      if now - contact.last_reminded_at > 2h:   ← 防止频繁提醒
        generate_openers(contact)
        notify("proactive_reminder")
        update(last_reminded_at = now)
```

### 7. 多平台管理

**平台注册表**（`registry.py`）：

```python
register("instagram", PlatformEntry(
    monitor_cls=IGMonitor,
    sender_cls=IGSender,
    syncer_cls=IGMessageSyncer,
))
register("tiktok", PlatformEntry(
    monitor_cls=TKMonitor,
    sender_cls=TKSender,
    syncer_cls=TKMessageSyncer,
))
```

**TabManager**（多平台时自动启用）：
- 每个平台分配独立 Chrome 标签页
- 缓存 WebSocket URL，标签页崩溃时自动重建
- 通过 URL 前缀匹配复用已有标签页
- 平台间操作互不干扰（per-platform asyncio.Lock）

**平台标签**：Telegram 通知自动标注 `[IG]` / `[TK]`，区分消息来源。

### 8. Chrome 浏览器自动化（CDP）

**连接流程**：

```
ensure_chrome()
  ├─ 检查 localhost:9222 是否可达
  ├─ 不可达 → 执行 chrome_setup.sh 启动 Chrome
  │    └─ --remote-debugging-port=9222
  │    └─ --user-data-dir=$HOME/.chrome-social-pulse-profile  ← 持久化登录
  └─ 可达 → 直接使用

connect(platform_id)
  ├─ GET http://localhost:9222/json     列出所有标签页
  ├─ TabManager 分配/复用标签页
  └─ websockets.connect(ws_url)         建立 WebSocket
```

**核心 CDP 命令**：

| 命令 | 用途 |
|------|------|
| `Runtime.evaluate` | 执行 JS 表达式（抓取 DOM） |
| `Runtime.callFunctionOn` | 执行带参数的 JS 函数 |
| `Input.insertText` | 向焦点元素输入文本 |
| `Input.dispatchKeyEvent` | 按键事件（Enter 发送） |
| `Page.navigate` | 页面导航 |
| `Page.captureScreenshot` | 截图（Base64 → PNG） |

**安全措施**：
- per-platform `asyncio.Lock` 防并发 CDP 命令
- 随机延迟（0.7-1.3x）防反爬检测
- 独立 `user-data-dir` 不干扰日常浏览器
- 文件权限 600（仅所有者读写）

### 9. 数据持久化

**contacts.json** — 联系人数据库：
```json
{
  "contacts": {
    "username": {
      "ig_username": "username",
      "display_name": "显示名",
      "platform": "instagram",
      "interest_level": "interested",
      "relationship_stage": "flirting",
      "proactive_interval_hours": 48,
      "last_chat_at": "2026-02-21T14:30:00",
      "message_count": 42,
      "messages": [
        {
          "id": "fp_abc123",
          "sender": "me",
          "content": "Hey!",
          "type": "text",
          "timestamp": "2026-02-21T14:30:00",
          "fingerprint": "abc123...",
          "sync_source": "thread_scrape"
        }
      ]
    }
  }
}
```

**状态文件**：

| 文件 | 内容 | 用途 |
|------|------|------|
| `last_state.json` | IG 收件箱快照 | 新消息检测（对比前后差异） |
| `state/tiktok_last_state.json` | TK 收件箱快照 | 同上 |
| `sync_state.json` | 同步进度 | 判定启动模式（首次/恢复/正常） |
| `.relationship_init_v2` | 标记文件 | 防止 AI 关系分析重复执行 |

**写入安全**：所有 JSON 文件采用原子写入（写 `.tmp` → `os.rename`），防断电损坏。

---

## 启动流程

```
main.py  asyncio.run(main())
  │
  ├─ 1. 日志初始化（文件 + 控制台）
  ├─ 2. create_orchestrator()              DI 装配所有组件
  ├─ 3. 注册信号处理（SIGINT/SIGTERM → 优雅关闭）
  ├─ 4. notifier.start()                   启动 Telegram Bot
  ├─ 5. startup_sync()                     按模式同步（首次/恢复/正常）
  ├─ 6. init_relationships()               AI 分析联系人关系
  └─ 7. asyncio.gather() 并行运行:
       ├─ polling_loop(instagram, delay=0s)    IG 轮询
       ├─ polling_loop(tiktok, delay=30s)      TK 轮询（错位 30s）
       ├─ reply_consumer()                     TG 回复 → 平台发送
       └─ relationship_loop()                  每 30min 关系提醒
```

**优雅关闭**：`SIGINT` → `orch.stop()` 设 `_running=False` → 所有循环退出 → `notifier.stop()` → 结束。

---

## 文件结构

```
├── main.py                    入口（asyncio.run）
├── orchestrator.py            编排器 + DI 工厂（create_orchestrator）
├── interfaces.py              8 个纯 ABC 接口（零实现）
├── models.py                  Frozen dataclass 数据模型
├── config.py                  .env 配置加载 + 别名解析
├── cdp_core.py                底层 CDP/WebSocket 协议
│
├── impl/
│   ├── cdp_browser.py         BrowserAutomation 实现
│   ├── cdp_base.py            CDP 模板基类（Monitor/Sender 共用逻辑）
│   ├── contacts_db_impl.py    JSONContactStore（联系人 + 消息 CRUD）
│   ├── ai_suggest_impl.py     OpenAI 建议引擎
│   ├── relationship_impl.py   关系追踪器
│   ├── tg_bot_impl.py         Telegram 通知渠道 + 命令处理
│   ├── tab_manager.py         多平台标签页管理
│   ├── registry.py            平台注册表
│   └── platforms/
│       ├── ig/
│       │   ├── monitor.py     IGMonitor — IG 收件箱监控
│       │   ├── sender.py      IGSender — IG 消息发送
│       │   ├── syncer.py      IGMessageSyncer — IG 深度历史同步
│       │   └── scripts.py     IG 专用 JS 脚本（DOM 抓取/滚动/输入）
│       └── tiktok/
│           ├── monitor.py     TKMonitor — TK 收件箱监控
│           ├── sender.py      TKSender — TK 消息发送
│           ├── syncer.py      TKMessageSyncer — TK 深度历史同步
│           └── scripts.py     TK 专用 JS 脚本
│
├── tests/
│   ├── mocks.py               Mock 实现（测试用）
│   └── test_smoke.py          冒烟测试
│
├── contacts.json              联系人数据库（运行时生成）
├── last_state.json            IG 收件箱状态快照
├── sync_state.json            同步进度追踪
├── state/                     平台状态目录
├── logs/                      日志文件
├── screenshots/               CDP 截图
├── .env.example               环境变量模板
└── requirements.txt           Python 依赖
```

---

## 安装与配置

### 前置要求

- Python 3.9+
- Chrome 浏览器
- Telegram Bot Token（[@BotFather](https://t.me/BotFather) 创建）
- OpenAI API Key（可选，无则跳过 AI 功能）

### 安装步骤

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 配置环境变量
cp .env.example .env
# 编辑 .env，填入 TG_BOT_TOKEN, TG_CHAT_ID 等

# 3. 启动
python3 main.py
# 首次运行会自动启动 Chrome，需手动登录 Instagram/TikTok
```

### 环境变量

```env
# ── 平台配置 ──
ENABLED_PLATFORMS=ig,tk        # 启用的平台（ig/tk/fb，逗号分隔）

# Instagram
IG_USERNAME=your_ig_username
CDP_PORT=9222

# TikTok
TK_ENABLED=true
TK_USERNAME=your_tiktok_username

# ── Telegram（必填）──
TG_BOT_TOKEN=your_bot_token
TG_CHAT_ID=your_chat_id

# ── OpenAI（可选）──
OPENAI_API_KEY=your_key
OPENAI_MODEL=gpt-4o-mini

# ── 轮询设置 ──
CHECK_INTERVAL_SECONDS=300     # 轮询间隔（秒）
MAX_RETRIES=3                  # 连续错误后退避
RETRY_DELAY_SECONDS=30         # 重试延迟
RELATIONSHIP_CHECK_INTERVAL=1800  # 关系检查间隔（30min）
```

### Chrome 连接原理

1. `main.py` 启动时调用 `ensure_chrome()`，自动启动远程调试 Chrome
2. 使用固定用户目录 `~/.chrome-social-pulse-profile`，Cookie 和登录状态持久化
3. **只需首次手动登录**，后续重启自动保持登录
4. 端口 `9222`，通过 WebSocket 连接标签页进行操控
5. 独立实例，不干扰日常浏览器

---

## 技术细节

- **CDP 通信**：WebSocket 连接 Chrome，`Runtime.evaluate` 执行 JS 抓取 DOM，`Input.insertText` + `dispatchKeyEvent` 模拟输入
- **DOM 抓取**：每个平台维护独立的 JS 脚本集（`scripts.py`），使用平台特定的 `data-e2e` / `role` 属性定位元素
- **消息历史滚动**：IG 使用 `flex-direction: column-reverse` 布局需 `scrollBy(0, -500)`；TK 使用标准向上滚动
- **去重**：`SHA256(sender|content|timestamp_minute)[:16]`，每联系人最多 500 条
- **安全**：CDP Lock 防并发、随机延迟防反爬、原子写入、文件权限 600、TG chat_id 鉴权
- **扩展**：新增平台只需实现 `Monitor` + `Sender` + `Syncer`（可选）+ `scripts.py`，在 `registry.py` 注册即可

## 测试

```bash
# 冒烟测试
python3 -m pytest tests/ -v

# TikTok 收件箱抓取测试（需 Chrome 运行 + TikTok 已登录）
python3 tests/test_tiktok.py

# TikTok Sender + Syncer 测试
python3 tests/test_tiktok_sender_syncer.py
```
