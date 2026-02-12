# IG-TG Bot

Instagram / Messenger 自动化消息管理系统。通过 Chrome DevTools Protocol (CDP) 监控社交平台私信，结合 Telegram Bot 实现消息通知、AI 回复建议和关系维护。

## 架构

```
                         ┌─────────────┐
                         │   main.py   │
                         └──────┬──────┘
                                │
                         ┌──────▼──────┐
                         │ orchestrator│ ← 组合根 + 3 个并行循环
                         │  .py        │   (轮询 / 回复 / 关系)
                         └──────┬──────┘
           ┌────────────────────┼────────────────────┐
           │ ABC 接口层         │                     │
    ┌──────▼──────┐     ┌──────▼──────┐      ┌───────▼───────┐
    │ interfaces  │     │   models    │      │    config     │
    │ (8 个 ABC)  │     │ (dataclass) │      │  (.env 配置)  │
    └──────┬──────┘     └─────────────┘      └───────────────┘
           │
    ┌──────▼──────────────────────────────────────────────────┐
    │ impl/                                                   │
    │  ├── cdp_browser.py    BrowserAutomation 实现            │
    │  ├── cdp_base.py       CDPBasedMonitor/Sender 模板基类   │
    │  ├── contacts_db_impl  JSONContactStore (JSON CRUD)     │
    │  ├── ai_suggest_impl   OpenAI 建议引擎                   │
    │  ├── relationship_impl 关系追踪器                        │
    │  ├── tg_bot_impl       Telegram 通知渠道                 │
    │  ├── tab_manager.py    多平台标签页管理                   │
    │  ├── registry.py       平台注册表                        │
    │  └── platforms/                                         │
    │       ├── ig/  monitor + sender + syncer + scripts      │
    │       └── fb/  monitor + sender                         │
    └─────────────────────────────────────────────────────────┘
           │
    ┌──────▼──────┐
    │  cdp_core   │ ← 底层 CDP/WebSocket 通信
    └─────────────┘
```

**核心设计**: 8 个纯 ABC 接口 (`interfaces.py`) + 依赖注入 (`create_orchestrator()` 工厂) + 平台注册表。所有具体实现在 `impl/` 目录下，通过构造函数注入依赖，不直接跨模块 import。

## 功能

### 消息监控
- CDP 抓取 IG/FB 收件箱 DOM，检测新消息
- 深度同步：进入对话详情页抓取完整消息历史
- 多模式同步：首次全量 / 正常轮询 / 停机恢复（轻度/深度）
- SHA256 指纹去重，断点续传

### Telegram 交互
- 新消息推送 + AI 回复建议按钮（一键发送）
- 自定义回复、关系提醒、开场白建议

| 命令 | 说明 |
|------|------|
| `/status` | Bot 状态（联系人数、消息总数） |
| `/contacts` | 联系人列表 |
| `/reply <name> <msg>` | 直接回复 |
| `/mark <name> <interested\|hot\|none>` | 标记兴趣等级 |
| `/stage <name> <new\|flirting\|dating>` | 设置关系阶段 |
| `/relationship [name]` | 关系面板 |

### AI 建议
- 回复建议：基于对话历史 + 关系阶段生成 3 条（保守/适中/大胆）
- 主动开场白：分享型 / 关联型 / 邀约型 / 互动型 / 问询型
- 关系分析：AI 自动判定兴趣等级和关系阶段

### 关系管理
- 三阶段：new (72h) → flirting (48h) → dating (24h)
- 超过间隔自动推送提醒，含 AI 开场白
- 操作：一键发送 / 自己写 / 换一组 / 稍后提醒 / 跳过

### 多平台
- 平台注册表动态管理，已支持 Instagram + FB Messenger
- TabManager 为每个平台分配独立 Chrome 标签页
- TG 通知自动标注 `[IG]` / `[FB]` 平台标签

## 文件结构

```
├── main.py              入口 (asyncio.run)
├── orchestrator.py      编排器 + DI 工厂
├── interfaces.py        8 个 ABC 接口
├── models.py            frozen dataclass 数据模型
├── config.py            .env 配置加载
├── cdp_core.py          底层 CDP 通信
├── impl/
│   ├── cdp_browser.py   BrowserAutomation
│   ├── cdp_base.py      CDP 模板基类
│   ├── contacts_db_impl.py  JSON 联系人存储
│   ├── ai_suggest_impl.py   OpenAI 建议引擎
│   ├── relationship_impl.py 关系追踪器
│   ├── tg_bot_impl.py      Telegram 渠道
│   ├── tab_manager.py      多标签页管理
│   ├── registry.py          平台注册表
│   └── platforms/
│       ├── ig/  monitor.py  sender.py  syncer.py  scripts.py
│       └── fb/  monitor.py  sender.py
├── tests/
│   ├── mocks.py         Mock 实现
│   └── test_smoke.py    冒烟测试
├── .env.example         环境变量模板
└── requirements.txt     依赖
```

## 安装

### 前置要求
- Python 3.9+
- Chrome 浏览器
- Telegram Bot Token
- OpenAI API Key（可选）

### 步骤

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 配置环境变量
cp .env.example .env
# 编辑 .env 填入 TG_BOT_TOKEN, TG_CHAT_ID 等

# 3. 启动 Chrome (远程调试模式)
/Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome \
  --remote-debugging-port=9222 \
  --user-data-dir="$HOME/.chrome-ig-bot"

# 4. 在 Chrome 中登录 Instagram，进入 direct/inbox/

# 5. 运行
python3 main.py
```

## 环境变量

```env
# 平台 (逗号分隔, ig/fb)
ENABLED_PLATFORMS=ig

# Instagram
IG_USERNAME=your_username
CDP_PORT=9222

# Telegram (必填)
TG_BOT_TOKEN=your_bot_token
TG_CHAT_ID=your_chat_id

# OpenAI (可选)
OPENAI_API_KEY=your_key
OPENAI_MODEL=gpt-4o-mini

# 轮询
CHECK_INTERVAL_SECONDS=300
```

## 运行流程

```
main.py
 ├─ create_orchestrator()  DI 组装
 ├─ start TG Bot
 ├─ startup_sync()         首次/恢复同步
 ├─ init_relationships()   AI 分析联系人关系
 └─ 并行运行:
     ├─ polling_loop       每 5min 检查收件箱 (每平台错位 30s)
     ├─ reply_consumer     消费 TG 回复 → 平台发送
     └─ relationship_loop  每 30min 检查到期联系人
```

## 测试

```bash
python3 -m pytest tests/ -v
```

## 技术细节

- **CDP 通信**: WebSocket 连接 Chrome，通过 `Runtime.evaluate` / `Input.dispatchKeyEvent` 操控页面
- **DOM 抓取**: `div[role="button"]` + `img` 识别对话行；`overflow-y` 容器滚动加载
- **消息历史滚动**: Instagram `flex-direction: column-reverse` 布局，需 `scrollBy(0, -500)` 加载历史
- **去重**: `SHA256(sender|content|timestamp_minute)[:16]`，每联系人最多 500 条
- **安全**: CDP Lock 防并发、随机延迟防反爬、原子写入、文件权限 600、TG 鉴权
