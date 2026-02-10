# IG-TG 自动化系统 — 详细设计方案

## 1. 项目背景

### 1.1 现有系统
```
~/.claude/skills/check-ig/scripts/
  ├── chrome_setup.sh      # 启动专用 Chrome（端口 9222，独立 profile）
  └── ig_checker.py        # CDP 读取 IG 消息/动态/故事

~/.claude/skills/reply-ig/scripts/
  └── ig_reply.py          # CDP 发送 IG 私信

/Users/wanglinhai/Desktop/IG/
  ├── contacts_db.py       # JSON 联系人数据库
  └── contacts.json        # 数据文件
```

### 1.2 现有问题
| 问题 | 说明 |
|------|------|
| 消息非结构化 | `ig_checker.py` 返回 `innerText` 纯文本，无法区分联系人/消息/时间 |
| CDP 代码重复 | `ig_checker.py` 和 `ig_reply.py` 有 ~70 行完全相同的代码 |
| 无自动化 | 每次需手动运行脚本，没有定时轮询 |
| 无通知 | 新消息无法主动推送到用户 |
| 数据库断联 | 消息获取与联系人数据库没有联动 |

### 1.3 目标
构建完整闭环系统：**IG 新消息 → 自动检测 → 存数据库 → TG 通知 + AI 回复建议 → 用户通过 TG 回复 → IG 发送**

---

## 2. 系统架构

### 2.1 整体架构图

```
┌─────────────────────────────────────────────────────────────────────────┐
│                        orchestrator.py（主进程）                         │
│                                                                         │
│  ┌─────────────────────────┐    ┌────────────────────────────────────┐  │
│  │    IG 轮询协程            │    │     TG Bot 协程                    │  │
│  │  （每 5 分钟执行一次）      │    │  （持续监听用户操作）               │  │
│  │                         │    │                                    │  │
│  │  poll_once()            │    │  - /reply 命令                     │  │
│  │    │                    │    │  - /status 命令                    │  │
│  │    ├─→ ensure_chrome()  │    │  - /contacts 命令                  │  │
│  │    ├─→ scrape_inbox()   │    │  - InlineKeyboard 按钮回调          │  │
│  │    ├─→ detect_new()     │    │  - 自由文本回复                     │  │
│  │    ├─→ save_to_db()     │    │                                    │  │
│  │    ├─→ ai_suggest()     │    │                                    │  │
│  │    └─→ tg_notify()     │    │                                    │  │
│  └─────────────────────────┘    └────────────────────────────────────┘  │
│                                                                         │
│                        asyncio.gather() 并行运行                         │
└──────────────────────────────┬──────────────────────────────────────────┘
                               │
              ┌────────────────┼────────────────┐
              ▼                ▼                ▼
    ┌──────────────┐  ┌──────────────┐  ┌──────────────┐
    │  cdp_core.py │  │ Telegram API │  │  OpenAI API  │
    │              │  │              │  │              │
    │  WebSocket   │  │  Bot HTTP    │  │  Chat API    │
    │  连接 Chrome  │  │  长轮询       │  │  生成建议     │
    └──────┬───────┘  └──────────────┘  └──────────────┘
           │
           ▼
    ┌──────────────┐
    │ Chrome 9222  │
    │ IG 专用实例   │
    │ ~/.chrome-ig │
    └──────┬───────┘
           │
           ▼
    ┌──────────────┐
    │  Instagram   │
    │  Web App     │
    └──────────────┘
```

### 2.2 模块依赖图

```
                    .env
                     │
                     ▼
                 config.py
                     │
         ┌───────────┼───────────┐
         ▼           ▼           ▼
    cdp_core.py  ai_suggest.py  contacts_db.py
         │                        ▲
    ┌────┴────┐                   │
    ▼         ▼                   │
ig_monitor  ig_sender ────────────┘
    │         ▲
    ▼         │
  tg_bot ─────┘
    │
    ▼
orchestrator.py
```

### 2.3 数据流详图

```
                          ┌──────────────┐
                          │  Instagram   │
                          │  /direct/    │
                          │  inbox/      │
                          └──────┬───────┘
                                 │ ① CDP: Page.navigate + JS DOM 解析
                                 ▼
                    ┌────────────────────────────┐
                    │      ig_monitor.py          │
                    │                            │
                    │  scrape_inbox() 返回:       │
                    │  ┌────────────────────────┐ │
                    │  │ display_name: "冰冰🦋"  │ │
                    │  │ last_message: "在吗？"   │ │
                    │  │ snippet_sender: "them"  │ │
                    │  │ relative_time: "1天"    │ │
                    │  │ thread_url: "/direct/t/"│ │
                    │  └────────────────────────┘ │
                    │                            │
                    │  ② 对比 last_state.json     │
                    │     ├─ 无变化 → 跳过         │
                    │     └─ 有新消息 → 继续 ↓      │
                    └─────────────┬──────────────┘
                                  │
                    ┌─────────────┼─────────────┐
                    ▼             │             ▼
          ┌──────────────┐       │    ┌──────────────────┐
          │contacts_db.py│       │    │  ai_suggest.py   │
          │              │       │    │                  │
          │ ③ 自动创建    │       │    │ ④ 发送到 OpenAI:  │
          │   联系人      │       │    │   - 联系人信息     │
          │ ③ 保存消息    │       │    │   - 历史对话       │
          │   记录        │───────│───→│   - 新消息内容     │
          │              │ 提供   │    │                  │
          │              │ 历史   │    │ 返回 3 条建议:    │
          └──────────────┘       │    │ ["好的","在呢","稍 │
                                 │    │  等一下"]          │
                                 │    └────────┬─────────┘
                                 │             │
                                 ▼             ▼
                    ┌────────────────────────────────────┐
                    │           tg_bot.py                 │
                    │                                    │
                    │ ⑤ 发送 Telegram 通知:               │
                    │ ┌────────────────────────────────┐ │
                    │ │ 📨 IG 新消息                     │ │
                    │ │ 来自: 冰冰🦋                     │ │
                    │ │ 内容: 在吗？                     │ │
                    │ │                                │ │
                    │ │ 💡 AI 建议:                     │ │
                    │ │ 1. 好的                        │ │
                    │ │ 2. 在呢                        │ │
                    │ │ 3. 稍等一下                     │ │
                    │ │                                │ │
                    │ │ [✉️ 好的] [✉️ 在呢] [✉️ 稍等]  │ │
                    │ │ [✍️ 自定义回复]                  │ │
                    │ └────────────────────────────────┘ │
                    └──────────────────┬─────────────────┘
                                       │
                        ┌──────────────┼──────────────┐
                        ▼              ▼              ▼
                   点击建议按钮    自定义回复模式    /reply 命令
                        │              │              │
                        └──────────────┼──────────────┘
                                       │
                                       ▼ ⑥
                              ┌──────────────────┐
                              │   ig_sender.py   │
                              │                  │
                              │ CDP: 打开收件箱    │
                              │ CDP: 找到联系人    │
                              │ CDP: 聚焦输入框    │
                              │ CDP: Input.insert │
                              │ CDP: Enter 发送   │
                              └────────┬─────────┘
                                       │
                                       ▼ ⑦
                              ┌──────────────────┐
                              │  contacts_db.py  │
                              │                  │
                              │  记录已发送消息    │
                              │  sender: "me"    │
                              └──────────────────┘
```

---

## 3. 文件清单与职责

```
/Users/wanglinhai/Desktop/IG/
│
├── .env                     ← 密钥和配置（不入 Git）
├── config.py                ← 配置加载器
├── requirements.txt         ← Python 依赖
│
├── cdp_core.py              ← CDP 通信基础层
├── ig_monitor.py            ← IG 收件箱监控
├── ig_sender.py             ← IG 消息发送
├── ai_suggest.py            ← AI 回复建议
├── tg_bot.py                ← Telegram 机器人
├── orchestrator.py          ← 主程序入口
│
├── contacts_db.py           ← [现有] 联系人数据库（小改）
├── contacts.json            ← [现有] 数据文件
├── last_state.json          ← 收件箱快照（自动生成）
│
└── logs/
    └── ig_bot.log           ← 运行日志
```

---

## 4. 各模块详细设计

### 4.1 config.py — 配置中心

**职责**：加载 `.env`，提供全局 `CONFIG` 字典。

```
.env 变量:
┌────────────────────────────┬──────────────────────┬────────────────────┐
│ 变量名                      │ 默认值                │ 说明               │
├────────────────────────────┼──────────────────────┼────────────────────┤
│ IG_USERNAME                │ kele.io              │ 仅用于显示/日志      │
│ CDP_PORT                   │ 9222                 │ Chrome 调试端口      │
│ CHROME_SETUP_SCRIPT        │ ~/.claude/skills/... │ Chrome 启动脚本路径  │
│ TG_BOT_TOKEN               │ (必填)               │ Telegram Bot Token │
│ TG_CHAT_ID                 │ (必填)               │ 你的 TG Chat ID    │
│ OPENAI_API_KEY             │ (可选)               │ OpenAI 密钥         │
│ OPENAI_MODEL               │ gpt-4o-mini          │ AI 模型             │
│ CHECK_INTERVAL_SECONDS     │ 300                  │ 轮询间隔（秒）       │
│ MAX_RETRIES                │ 3                    │ 连续错误容忍次数      │
│ RETRY_DELAY_SECONDS        │ 30                   │ 重试间隔             │
│ RATE_LIMIT_BACKOFF_SECONDS │ 600                  │ 被限流后退避时间      │
└────────────────────────────┴──────────────────────┴────────────────────┘
```

**接口**：
```python
from config import CONFIG
CONFIG["tg_bot_token"]   # 获取配置值
CONFIG["cdp_port"]       # int 类型，已转换
```

---

### 4.2 cdp_core.py — CDP 通信基础层

**职责**：抽取 `ig_checker.py`（9-98行）和 `ig_reply.py`（9-76行）中重复的 CDP 代码，提供统一接口。

**来源映射**：
```
ig_checker.py  ig_reply.py  →  cdp_core.py
─────────────  ───────────     ───────────
next_id()      next_id()       next_id()          # 完全相同
get_ws_url()   get_ws_url()    get_ws_url(port)   # 参数化端口
cdp()          cdp()           cdp()              # 完全相同
js()           js()            js()               # 完全相同
nav()          (内联)           nav()              # 提取
screenshot()   screenshot()    screenshot()       # 合并
dismiss_popup  dismiss_popup   dismiss_popups()   # 完全相同
check_login()  (无)            check_login()      # 提升到公共层
(无)           (无)            connect(port)      # 新增：便捷连接
(无)           (无)            ensure_chrome()    # 新增：自动启动
(无)           (无)            _cdp_lock          # 新增：并发锁
```

**新增功能**：

```python
# 1. 便捷连接（合并 get_ws_url + websockets.connect）
async def connect(port=9222) -> websocket:
    """获取 WS URL 并连接，如果无页面则自动创建新标签页"""

# 2. 自动启动 Chrome
async def ensure_chrome(port=9222, setup_script=None) -> bool:
    """检查 Chrome 是否运行，未运行则调用 chrome_setup.sh 启动"""

# 3. 并发锁（防止轮询和回复同时操作 CDP）
_cdp_lock = asyncio.Lock()
async def acquire():   # 获取锁
async def release():   # 释放锁
```

**并发控制示意**：
```
时间 ─────────────────────────────────────→

轮询协程:  [获取锁]──[抓取收件箱]──[释放锁]
                                              [获取锁]──[抓取]──[释放]
TG回复:              等待...                [获取锁]──[发送消息]──[释放锁]

锁确保同一时间只有一个操作使用 Chrome 标签页
```

---

### 4.3 ig_monitor.py — 收件箱监控

**职责**：结构化抓取 IG 收件箱，对比历史状态，检测新消息。

**核心流程**：
```
check_for_new()
  │
  ├─① connect(9222)
  ├─② check_login()          ← 登录检查
  ├─③ nav("/direct/inbox/")  ← 打开收件箱
  ├─④ scrape_inbox()          ← JS DOM 解析（核心）
  │     │
  │     └─ 返回: [{display_name, last_message, snippet_sender, relative_time}]
  │
  ├─⑤ load_last_state()      ← 读取上次快照
  ├─⑥ detect_new_messages()   ← 对比，只保留对方发的新消息
  ├─⑦ save_state()            ← 保存当前快照
  │
  └─ 返回: new_messages[]
```

**JS DOM 抓取策略**（`scrape_inbox()`）：

```
IG 收件箱 DOM 结构:
┌──────────────────────────────────────────┐
│ <div role="list">                        │
│   ├── <div> (conversation row)           │
│   │     ├── <a href="/direct/t/12345/">  │
│   │     │     ├── <img> (头像)            │
│   │     │     ├── <span> "冰冰🦋"  (名字) │
│   │     │     ├── <span> "在吗？"  (消息)  │
│   │     │     └── <span> "1天"    (时间)  │
│   │     └── <div> (未读蓝点)              │
│   ├── <div> (next conversation)          │
│   ...                                    │
└──────────────────────────────────────────┘

抓取逻辑:
1. 选择器: [role="list"] > div, 回退: a[href*="/direct/t/"]
2. 每个 row 内提取所有 <span> 文本
3. 第一个 span → display_name
4. 最后一个匹配时间正则的 span → relative_time
   正则: /^(\d+\s*(天|周|小时|分钟|秒|[dhmsw])|在线|刚刚|Active|Just now)/
5. 中间的 span → last_message
6. 检查 "你：" / "You:" 前缀 → snippet_sender = "me" / "them"
7. 提取 <a href="/direct/t/xxx/"> → thread_url
```

**状态对比算法**（`detect_new_messages()`）：

```
对于当前收件箱的每个对话:
  │
  ├─ display_name 不在 last_state 中？
  │     └─ YES → 新对话，加入 new_messages
  │
  ├─ last_message 与上次不同？
  │     ├─ snippet_sender == "them" → 对方发了新消息，加入 new_messages
  │     └─ snippet_sender == "me"  → 是我自己发的，跳过
  │
  └─ last_message 相同 → 无变化，跳过
```

**last_state.json 格式**：
```json
{
  "conversations": {
    "冰冰🦋": {
      "last_message": "在吗？",
      "snippet_sender": "them",
      "relative_time": "1天",
      "seen_at": "2026-02-10T17:40:00"
    },
    "Lalita Thongmee": {
      "last_message": "Honey, can I ask you out for din...",
      "snippet_sender": "me",
      "relative_time": "1周",
      "seen_at": "2026-02-10T17:40:00"
    }
  },
  "checked_at": "2026-02-10T17:40:00"
}
```

---

### 4.4 ig_sender.py — 消息发送

**职责**：重构 `ig_reply.py`，使用 `cdp_core`，提供可调用接口。

**来源映射**：
```
ig_reply.py              →  ig_sender.py
───────────                  ──────────
lines 1-76 (CDP 代码)        删除，改用 import cdp_core
find_and_click_contact()     find_and_click_contact(ws, name)  # 保留逻辑
send_message()               send_message(ws, message)         # 保留逻辑
reply()                      reply_to(contact_name, message)   # 改名+返回值
```

**发送流程**：
```
reply_to("冰冰🦋", "在的")
  │
  ├─① cdp_core.connect(port)
  ├─② nav("/direct/inbox/")
  ├─③ dismiss_popups()
  ├─④ find_and_click_contact("冰冰🦋")
  │     ├─ 精确匹配 span.textContent
  │     ├─ 回退: 模糊匹配
  │     └─ 失败: 返回可用联系人列表
  ├─⑤ send_message("在的")
  │     ├─ 聚焦 [role="textbox"]
  │     ├─ Input.insertText("在的")
  │     └─ keyDown+keyUp Enter
  └─⑥ 返回 {success: true/false, ...}
```

---

### 4.5 ai_suggest.py — AI 回复建议

**职责**：调用 OpenAI API 生成回复建议。

**接口**：
```python
def get_suggestions(
    contact_name: str,          # "冰冰🦋"
    incoming_message: str,      # "在吗？"
    conversation_history: list, # 最近 10 条消息
    contact_info: dict,         # 联系人备注/分类
    num_suggestions: int = 3    # 建议数量
) -> list[str]:                 # ["在呢", "好的，什么事？", "稍等一下"]
```

**Prompt 设计**：
```
System: 你是一个帮助撰写 Instagram 私信回复的助手。
        生成简短、自然、随意的回复。
        匹配来信语言（中文/英文/泰文等）。
        每条回复不超过 100 字符。
        返回 JSON 数组格式。

User:   联系人备注: 朋友，泰国人
        最近对话:
        冰冰🦋: 你好呀
        Me: 你好~
        冰冰🦋: 在吗？

        请生成 3 条回复建议（JSON 数组）:
```

**降级策略**：
```
OPENAI_API_KEY 未设置？
  └─ YES → 返回空列表 []，系统正常运行（TG 通知不含建议部分）
  └─ NO  → 调用 API
             ├─ 成功 → 解析 JSON 数组返回
             └─ 失败 → 记录日志，返回空列表
```

---

### 4.6 tg_bot.py — Telegram 机器人

**职责**：发送通知、处理回复、提供管理命令。

**TG 消息模板**：
```
┌──────────────────────────────────────┐
│ 📨 IG 新消息                          │
│ 来自: 冰冰🦋                          │
│ 内容: 在吗？                          │
│                                      │
│ 💡 AI 建议:                          │
│ 1. 在呢                              │
│ 2. 好的，什么事？                      │
│ 3. 稍等一下                           │
│                                      │
│ ┌─────────┐ ┌──────────────┐        │
│ │ ✉️ 在呢  │ │ ✉️ 好的什么事 │        │
│ └─────────┘ └──────────────┘        │
│ ┌───────────┐ ┌──────────────┐      │
│ │ ✉️ 稍等   │ │ ✍️ 自定义回复 │      │
│ └───────────┘ └──────────────┘      │
└──────────────────────────────────────┘
```

**交互流程**：
```
用户操作                          系统响应
────────                         ────────

点击 [✉️ 在呢]
  └─→ callback_data = "reply:冰冰🦋:在呢"
       └─→ ig_sender.reply_to("冰冰🦋", "在呢")
            ├─ 成功 → 编辑消息: "✅ 已发送给 冰冰🦋: 在呢"
            └─ 失败 → 编辑消息: "❌ 发送失败: ..."

点击 [✍️ 自定义回复]
  └─→ callback_data = "custom:冰冰🦋"
       └─→ 编辑消息: "✍️ 请输入给 冰冰🦋 的回复，下一条消息将发送给 TA"
            └─→ 用户输入: "我在开会，晚点聊"
                 └─→ ig_sender.reply_to("冰冰🦋", "我在开会，晚点聊")
                      └─→ "✅ 已发送"

/reply 冰冰🦋 我在开会
  └─→ ig_sender.reply_to("冰冰🦋", "我在开会")
       └─→ "✅ 已发送"

/status
  └─→ 📊 Bot 状态
       联系人: 15
       消息总数: 234
       上次检查: 2026-02-10 17:40:00
       追踪对话: 8 个

/contacts
  └─→ - 冰冰🦋 [friend]
       - Lalita Thongmee [friend]
       - ...
```

---

### 4.7 contacts_db.py — 联系人数据库（小改）

**新增函数**：
```python
def get_latest_message(ig_username) -> dict | None:
    """返回最近一条消息"""

def contact_exists(ig_username) -> bool:
    """快速检查联系人是否存在"""
```

**现有函数不变**，完全向后兼容。

**数据模型**（不变）：
```json
{
  "contacts": {
    "冰冰🦋": {
      "ig_username": "冰冰🦋",
      "display_name": "冰冰🦋",
      "nickname": "",
      "notes": "Auto-created by IG monitor",
      "tags": [],
      "category": "unknown",
      "avatar_url": "",
      "created_at": "2026-02-10T17:40:00",
      "updated_at": "2026-02-10T17:45:00",
      "last_chat_at": "2026-02-10T17:45:00",
      "message_count": 3,
      "messages": [
        {"id": "a1b2c3d4", "sender": "冰冰🦋", "content": "在吗？", "type": "text", "timestamp": "..."},
        {"id": "e5f6g7h8", "sender": "me", "content": "在呢", "type": "text", "timestamp": "..."}
      ]
    }
  }
}
```

---

### 4.8 orchestrator.py — 主程序

**职责**：启动 TG Bot + IG 轮询，并行运行，统一错误处理。

**运行模式**：
```
python3 orchestrator.py
  │
  ├─ 初始化日志
  ├─ 加载配置
  ├─ 创建 TG Bot Application
  │
  └─ asyncio.gather(
       tg_app.updater.start_polling(),   ← TG 监听协程
       run_polling_loop(tg_app)          ← IG 轮询协程
     )
```

**轮询循环状态机**：
```
                    ┌──────────┐
                    │  等待中   │ ← asyncio.sleep(300)
                    └────┬─────┘
                         │ 5 分钟到
                         ▼
                    ┌──────────┐
                    │ 执行轮询  │ ← poll_once()
                    └────┬─────┘
                         │
              ┌──────────┼──────────┐
              ▼          ▼          ▼
         ┌────────┐ ┌────────┐ ┌────────┐
         │ 成功    │ │ 普通错误│ │ 429    │
         │        │ │        │ │ 限流    │
         └───┬────┘ └───┬────┘ └───┬────┘
             │          │          │
             │     错误计数+1   退避 10 分钟
             │          │          │
             │     ┌────┴────┐     │
             │     │ ≥3 次？  │     │
             │     └────┬────┘     │
             │     YES  │  NO     │
             │   退避2分钟 等30秒    │
             │          │          │
             └──────────┼──────────┘
                        │
                        ▼
                   回到「等待中」
```

---

## 5. 错误处理策略

```
┌──────────────────┬─────────────────────┬─────────────────────┬──────────────┐
│ 错误类型          │ 检测方式             │ 自动处理              │ TG 通知？     │
├──────────────────┼─────────────────────┼─────────────────────┼──────────────┤
│ Chrome 未运行     │ 连接 9222 失败       │ 调用 chrome_setup.sh │ 仅自动恢复   │
│                  │                     │ 自动启动              │ 失败时通知    │
├──────────────────┼─────────────────────┼─────────────────────┼──────────────┤
│ Chrome 无页面     │ /json 返回 []       │ PUT /json/new 自动   │ 否           │
│                  │                     │ 创建新标签页           │              │
├──────────────────┼─────────────────────┼─────────────────────┼──────────────┤
│ IG 登录过期       │ check_login() False │ 跳过本轮              │ ⚠️ 请手动登录 │
├──────────────────┼─────────────────────┼─────────────────────┼──────────────┤
│ IG 限流 429       │ 页面含 429 错误      │ 退避 10 分钟          │ ⚠️ 被限流     │
├──────────────────┼─────────────────────┼─────────────────────┼──────────────┤
│ WebSocket 断开    │ 连接异常             │ 重试 3 次/间隔 30 秒  │ 3次都失败时   │
├──────────────────┼─────────────────────┼─────────────────────┼──────────────┤
│ DOM 结构变化       │ scrape_inbox()空    │ 回退 innerText 模式   │ ⚠️ 解析可能   │
│                  │                     │                     │ 异常          │
├──────────────────┼─────────────────────┼─────────────────────┼──────────────┤
│ OpenAI 失败       │ API 异常             │ 返回空建议列表        │ 否（静默降级）│
├──────────────────┼─────────────────────┼─────────────────────┼──────────────┤
│ TG 发送失败       │ 发送异常             │ 记录日志，重试 1 次   │ N/A          │
├──────────────────┼─────────────────────┼─────────────────────┼──────────────┤
│ IG 发送失败       │ send_message 失败    │ 记录日志              │ ❌ 发送失败    │
└──────────────────┴─────────────────────┴─────────────────────┴──────────────┘

原则: 主循环永不崩溃。需人工干预时通过 TG 通知。
```

---

## 6. 实施顺序

```
Phase 1: 基础设施                    Phase 2: 核心监控
─────────────────                    ─────────────────
 Step 1                               Step 3
 .env + config.py                     ig_monitor.py ← 最复杂
 + requirements.txt                   (JS DOM 解析需迭代测试)
       │                                    │
       ▼                               Step 4
 Step 2                               contacts_db.py 小改
 cdp_core.py                          (新增 2 个函数)
 (从现有脚本抽取)
       │
       ▼
Phase 3: 通知与 AI                   Phase 4: 发送
─────────────────                    ──────────────
 Step 5                               Step 7
 ai_suggest.py                        ig_sender.py
 (OpenAI 封装)                        (重构 ig_reply.py)
       │
       ▼
 Step 6
 tg_bot.py
 (通知 + 按钮 + 命令)
       │
       ▼
Phase 5: 集成
──────────────
 Step 8
 orchestrator.py
 (主程序，串联一切)
       │
       ▼
 测试 & 上线
```

---

## 7. 启动与运行

```bash
# 首次安装
cd /Users/wanglinhai/Desktop/IG
pip3 install -r requirements.txt

# 编辑 .env 填入密钥
vim .env

# 确保 Chrome 已启动
bash ~/.claude/skills/check-ig/scripts/chrome_setup.sh

# 启动系统
python3 orchestrator.py

# 日志查看
tail -f logs/ig_bot.log
```

**运行后的系统状态**：
```
进程: python3 orchestrator.py
  ├── TG Bot 协程: 监听 Telegram 消息/命令/按钮
  └── IG 轮询协程: 每 5 分钟检查 Instagram 收件箱

外部依赖:
  ├── Chrome 9222 端口 (本地)
  ├── Telegram Bot API (远程)
  └── OpenAI API (远程，可选)
```
