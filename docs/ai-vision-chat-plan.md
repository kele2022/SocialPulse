# AI Vision 自动聊天系统 — 完整方案

> 目标：自动和喜欢的女生聊天、维系感情，跨 IG / TikTok 等平台
> 硬件：NVIDIA A6000 (48GB VRAM) + 高级 AI API Key
> 日期：2026-02-22

---

## 一、核心需求

1. **自动回复** — 检测到女生发来新消息，AI 生成自然回复并发送
2. **主动聊天** — 根据关系阶段、时间、她的喜好，主动发起对话
3. **维系感情** — 记住每个女生的性格/喜好/聊天历史，个性化互动
4. **多平台** — Instagram、TikTok，未来可扩展小红书、WhatsApp 等
5. **人工兜底** — 通过 Telegram 监控、干预、手动接管

---

## 二、架构总览

```
┌─────────────────────────────────────────────────────────┐
│                   Telegram 控制台（你的手机）               │
│  /list  /add  /profile  /pause  /auto  /reply  /style   │
└──────────────────────────┬──────────────────────────────┘
                           │
              ┌────────────▼─────────────┐
              │       调度中心 (Python)      │
              │  · 定时轮询（每 5 分钟）       │
              │  · 主动聊天调度               │
              │  · 任务队列                  │
              │  · 联系人/关系状态管理         │
              └────────────┬─────────────┘
                           │
          ┌────────────────┼────────────────┐
          ▼                ▼                ▼
     ┌─────────┐     ┌─────────┐     ┌──────────┐
     │ IG Agent │     │ TK Agent│     │ 未来平台   │
     └────┬────┘     └────┬────┘     └──────────┘
          │                │
          ▼                ▼
┌──────────────────────────────────────────────────┐
│          👁 视觉操作层 — "眼睛"                      │
│                                                  │
│  CDP 截图 → AI 看屏幕 → 返回坐标/内容 → CDP 执行     │
│                                                  │
│  本地模型：UI-TARS-1.5-7B (vLLM, ~17GB VRAM)      │
│  备选：Qwen2.5-VL-7B / GUI-Actor-7B              │
└──────────────────────────────────────────────────┘
          │
          ▼
┌──────────────────────────────────────────────────┐
│          🧠 对话引擎 — "大脑"                       │
│                                                  │
│  · 理解她说了什么（多语言）                          │
│  · 根据关系阶段 + 她的性格 → 选择聊天策略             │
│  · 生成自然、有个性的回复                           │
│  · 记住聊天历史和她的喜好                           │
│                                                  │
│  云端 API：GPT-4o / Claude / DeepSeek             │
│  本地备用：Qwen2.5-7B-Chat (~17GB VRAM)           │
└──────────────────────────────────────────────────┘
```

### A6000 显存分配 (48GB)

| 模型 | 用途 | VRAM | 部署方式 |
|------|------|------|---------|
| UI-TARS-1.5-7B | 视觉操作（眼睛） | ~17 GB | vLLM FP16 |
| Qwen2.5-7B-Chat | 本地聊天备用（大脑） | ~17 GB | vLLM FP16 |
| 余量 | KV cache + 系统 | ~14 GB | — |

> 日常只需跑"眼睛"模型（17GB），"大脑"用云端 API。
> 云端 API 不可用时，切换到本地 Qwen2.5-7B 作为备用。

---

## 三、两层 AI 详解

### 3.1 眼睛层：UI-TARS-1.5-7B

**职责**：替代所有 JavaScript 选择器，用"看"代替"查 DOM"

| 操作 | 现有代码方式 | AI 视觉方式 |
|------|------------|-----------|
| 识别新消息 | `querySelectorAll('[data-e2e="chat-list-item"]')` | "这个截图里哪些对话有新消息未读？" |
| 判断消息发送者 | `getBoundingClientRect()` 计算气泡位置 | "这条消息是我发的还是对方发的？" |
| 点击联系人 | 遍历 DOM 匹配文字 | "点击名字为冰冰的对话" → 返回坐标 |
| 找到输入框 | `querySelector('div[role="textbox"]')` | "找到消息输入框" → 返回坐标 |
| 点击发送 | 查找 button 元素 | "点击发送按钮" → 返回坐标 |
| 读取聊天记录 | 解析 DOM 文本节点 | "读取这个对话的所有消息内容" |

**部署方式**：
```bash
# vLLM 启动 UI-TARS-1.5-7B，提供 OpenAI 兼容 API
python -m vllm.entrypoints.openai.api_server \
    --model ByteDance-Seed/UI-TARS-1.5-7B \
    --port 8100 \
    --dtype float16 \
    --max-model-len 4096 \
    --trust-remote-code
```

**调用方式**：
```python
import base64, httpx

async def vision_query(screenshot_png: bytes, prompt: str) -> str:
    """发送截图给本地 UI-TARS，获取视觉理解结果"""
    b64 = base64.b64encode(screenshot_png).decode()
    resp = await httpx.AsyncClient().post("http://localhost:8100/v1/chat/completions", json={
        "model": "ByteDance-Seed/UI-TARS-1.5-7B",
        "messages": [{
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                {"type": "text", "text": prompt}
            ]
        }],
        "max_tokens": 1024
    })
    return resp.json()["choices"][0]["message"]["content"]
```

**备选模型**（同样适配 A6000）：

| 模型 | 参数 | VRAM | 特点 |
|------|------|------|------|
| UI-TARS-1.5-7B | 7B | ~17 GB | GUI 操作 SOTA，字节出品 |
| Qwen2.5-VL-7B | 7B | ~17 GB | 通用视觉理解更强 |
| GUI-Actor-7B | 7B | ~17 GB | 微软出品，坐标预测最准 |
| ShowUI-2B | 2B | ~5 GB | 超轻量，可和大模型并跑 |
| CogAgent-9B | 9B | ~29 GB | 中英文 GUI 理解 |

### 3.2 大脑层：对话引擎

**职责**：理解对话、生成回复、管理关系策略

**云端 API 选择**（按推荐排序）：

| 服务 | 模型 | 中文能力 | 聊天自然度 | 内容审核风险 | 价格 |
|------|------|---------|----------|------------|------|
| OpenAI | GPT-4o | 优秀 | 最自然 | 低 | 中等 |
| Anthropic | Claude 3.5/4 | 优秀 | 非常自然 | 低 | 中等 |
| DeepSeek | DeepSeek-V3 | 优秀 | 自然 | 中（国内审核） | 极便宜 |
| 豆包 | doubao-pro | 优秀 | 自然 | 高（字节审核严） | 极便宜 |
| 阿里 | Qwen-Max | 优秀 | 自然 | 中 | 便宜 |
| 月之暗面 | Kimi | 优秀 | 自然 | 较低 | 中等 |

> **推荐**：GPT-4o 或 Claude 作为主力（无审核问题），DeepSeek 作为备用（便宜）。
> 恋爱/暧昧类对话，中国 AI 的内容审核可能拦截，需注意。

**本地备用**：Qwen2.5-7B-Chat（A6000 同时跑两个 7B 模型）

---

## 四、关系维系策略系统

### 4.1 关系阶段

```
stranger → acquaintance → chatting → flirting → close → dating
 陌生人      认识          聊天中       暧昧       亲密     恋爱中
```

每个阶段的 AI 行为不同：

| 阶段 | 回复风格 | 主动频率 | 话题策略 |
|------|---------|---------|---------|
| stranger | 礼貌友好、简短 | 不主动 | 找共同话题 |
| acquaintance | 轻松幽默 | 偶尔（2-3天） | 问她的事、分享有趣内容 |
| chatting | 活泼、适当关心 | 每天 1-2 次 | 日常分享、深入了解 |
| flirting | 暧昧、撩、制造心跳 | 每天 2-3 次 | 暗示、夸赞、制造暧昧 |
| close | 关心、甜蜜、记住细节 | 每天多次 | 早安晚安、关心她的事 |
| dating | 深度情感互动 | 自然频率 | 计划见面、情感支持 |

### 4.2 个性化档案

每个女生维护独立档案（存储在 contacts.json 或数据库）：

```json
{
  "name": "冰冰",
  "platform": "instagram",
  "username": "bingbing_cute",
  "stage": "flirting",
  "personality": "活泼、爱撒娇、偶尔高冷",
  "language": "zh",
  "likes": ["奶茶", "旅行", "猫咪", "看剧"],
  "dislikes": ["早起", "加班"],
  "topics_discussed": ["工作压力", "周末计划", "她的猫"],
  "important_dates": {
    "birthday": "03-15",
    "first_chat": "2026-01-10"
  },
  "chat_style_preference": "撒娇甜蜜型",
  "response_delay": {
    "min_seconds": 120,
    "max_seconds": 480,
    "pattern": "不要秒回，偶尔慢一点制造期待感"
  },
  "active_hours": "10:00-23:00",
  "notes": "上次说这周要去三亚旅行，记得问她玩得怎么样",
  "last_interaction": "2026-02-22T15:00:00",
  "mood_history": [
    {"date": "2026-02-21", "mood": "开心", "reason": "升职了"},
    {"date": "2026-02-20", "mood": "低落", "reason": "和朋友吵架"}
  ],
  "conversation_summary": "最近在聊旅行计划，她对三亚很期待。之前聊过她的猫叫'团子'。她喜欢被夸可爱。"
}
```

### 4.3 AI System Prompt 模板

```
你是一个{chat_style}的男生，正在通过{platform}和{name}聊天。

## 你的人设
- 性格：幽默、温柔、有自己的生活、不卑不亢
- 职业：{your_profession}
- 爱好：{your_hobbies}

## 关于她
- 名字：{name}
- 性格：{personality}
- 喜好：{likes}
- 最近状态：{recent_mood}
- 你们的关系阶段：{stage}

## 聊天策略（{stage}阶段）
{stage_specific_strategy}

## 重要规则
1. 回复要简短自然（10-50字为主），像真人聊天
2. 偶尔用表情/emoji，但不要过多
3. 不要每句话都问问题，有时候分享自己的事
4. 记住她说过的细节，适时提起
5. 不要太完美，偶尔犯小错更真实
6. 如果她情绪低落，先共情再引导
7. 不要发长段文字，一次 1-2 句话

## 最近聊天记录
{recent_messages}

## 她刚说
"{her_latest_message}"

请生成一条自然的回复（只输出回复内容，不要解释）：
```

---

## 五、主动聊天引擎

### 5.1 触发规则

```python
PROACTIVE_RULES = {
    # 早安消息（close 阶段以上）
    "morning_greeting": {
        "min_stage": "close",
        "time_window": "08:00-10:00",
        "cooldown_hours": 24,
        "prompt": "生成一条早安消息，温馨但不油腻"
    },

    # 超时关心（超过 N 小时没聊）
    "idle_care": {
        "acquaintance": {"idle_hours": 72, "prompt": "自然地打个招呼"},
        "chatting": {"idle_hours": 36, "prompt": "关心她最近怎么样"},
        "flirting": {"idle_hours": 24, "prompt": "找个有趣的话题撩她"},
        "close": {"idle_hours": 12, "prompt": "表达想她的感觉"},
    },

    # 特殊日期
    "birthday": {
        "prompt": "生成一条走心的生日祝福"
    },

    # 随机分享（模拟真人行为）
    "random_share": {
        "min_stage": "chatting",
        "probability": 0.2,  # 每次检查 20% 概率触发
        "time_window": "11:00-22:00",
        "cooldown_hours": 8,
        "prompt": "根据她的喜好{likes}，分享一个有趣的话题/发现"
    },

    # 延续上次话题
    "follow_up": {
        "min_stage": "chatting",
        "condition": "上次对话未自然结束",
        "idle_hours_min": 2,
        "idle_hours_max": 8,
        "prompt": "延续上次话题，自然地继续聊"
    }
}
```

### 5.2 防机器人感措施

```python
ANTI_BOT_CONFIG = {
    # 回复延迟：不秒回，模拟真人阅读+思考时间
    "reply_delay": {
        "base_seconds": 60,           # 基础延迟
        "per_char_seconds": 2,        # 每个字符额外延迟
        "random_range": [30, 300],    # 随机波动
        "busy_hours": {               # 工作时间回复更慢
            "09:00-18:00": {"multiplier": 2.0},
            "23:00-08:00": {"multiplier": 0},  # 深夜不回
        }
    },

    # 偶尔"打字中"状态（通过 focus 输入框触发）
    "typing_indicator": {
        "enabled": True,
        "duration_seconds": [3, 15]  # 随机持续时间
    },

    # 偶尔不回复（模拟忙碌）
    "skip_reply": {
        "probability": 0.05,  # 5% 概率延迟到下一轮
        "max_skip_count": 1   # 最多跳过 1 轮
    },

    # 消息风格变化
    "style_variation": {
        "typo_probability": 0.03,      # 3% 概率打错字
        "emoji_variation": True,        # emoji 使用不固定
        "message_length_variation": 0.3 # 长度浮动 ±30%
    }
}
```

---

## 六、安全与控制机制

### 6.1 Telegram 控制命令

```
基础命令：
  /list                  — 所有联系人列表 + 关系阶段 + 最后互动时间
  /status                — 系统运行状态 + 今日统计

联系人管理：
  /add <名字> <平台>      — 添加新目标（如 /add 冰冰 ig）
  /remove <名字>          — 删除联系人
  /profile <名字>         — 查看她的完整档案
  /stage <名字> <阶段>     — 手动调整关系阶段
  /style <名字> <风格>     — 设置聊天风格（甜蜜/幽默/高冷/撒娇）
  /note <名字> <备注>      — 添加备注信息
  /likes <名字> <喜好>     — 记录她的喜好

控制：
  /auto on|off            — 全局自动回复开关
  /pause <名字>           — 暂停某人的自动回复（你手动接管）
  /resume <名字>          — 恢复自动回复
  /speed <名字> fast|normal|slow — 回复速度
  /proactive on|off       — 主动聊天开关

手动操作：
  /reply <名字> <内容>     — 手动发送指定内容
  /suggest <名字>          — AI 生成 3 条候选回复，你选一条
  /history <名字> [N]      — 最近 N 条聊天记录
  /summary <名字>          — AI 生成对话摘要
```

### 6.2 安全拦截

```python
SAFETY_RULES = {
    # 这些关键词出现时，暂停自动回复，推送到 TG 等你处理
    "pause_keywords": [
        "钱", "转账", "借", "红包", "bank",
        "地址", "住哪", "来找我", "开房",
        "分手", "不想聊了", "别烦我", "拉黑",
        "结婚", "见家长", "怀孕",
    ],

    # 她的情绪异常时暂停
    "emotion_detection": {
        "angry": "暂停并通知：她可能生气了",
        "sad": "暂停并通知：她可能不开心",
        "confused": "暂停并通知：她可能困惑",
    },

    # 预览模式：发送前先给你看
    "preview_mode": {
        "enabled": True,             # 开启预览
        "timeout_seconds": 30,       # 30 秒无反对则自动发送
        "always_preview_stages": ["stranger", "acquaintance"],  # 早期阶段必须预览
    },

    # 每日限制
    "daily_limits": {
        "max_auto_replies_per_contact": 30,
        "max_proactive_messages_per_contact": 5,
    }
}
```

### 6.3 每日报告

```
每天 23:00 推送到 Telegram：

📊 今日聊天报告 (2026-02-22)

👩 冰冰 [IG] — 暧昧期
   💬 对话 12 轮 | 🤖 自动 8 条 | ✋ 手动 0 条
   📈 关系趋势：↑ 积极（她主动找你 3 次）
   💡 建议：可以约她周末出来

👩 小美 [TK] — 聊天中
   💬 对话 5 轮 | 🤖 自动 5 条 | ✋ 手动 0 条
   📈 关系趋势：→ 平稳
   💡 建议：多分享有趣的事，增加互动

📊 总计：自动回复 13 条 | 主动消息 3 条 | 拦截 0 条
```

---

## 七、视觉操作流程详解

### 7.1 被动回复流程

```
                    ┌──────────────┐
                    │  定时触发(5min) │
                    └──────┬───────┘
                           ▼
                ┌─────────────────────┐
                │ CDP: Page.captureScreenshot │
                │ 截取收件箱页面              │
                └──────────┬──────────┘
                           ▼
                ┌─────────────────────┐
                │ 眼睛 AI (UI-TARS):     │
                │ "列出所有有新消息的对话，  │
                │  包括名字和最后一条消息"   │
                └──────────┬──────────┘
                           ▼
                    有新消息？─── 否 ──→ 等待下一轮
                       │ 是
                       ▼
                ┌─────────────────────┐
                │ 眼睛 AI: "点击名字为     │
                │ '冰冰'的对话"           │
                │ → 返回坐标 (x, y)       │
                └──────────┬──────────┘
                           ▼
                ┌─────────────────────┐
                │ CDP: Input.dispatchMouseEvent │
                │ 点击坐标，进入对话页      │
                └──────────┬──────────┘
                           ▼
                      等待 2 秒
                           ▼
                ┌─────────────────────┐
                │ CDP: 再次截图            │
                │ 眼睛 AI: "读取所有消息，   │
                │  区分发送者，格式化输出"   │
                └──────────┬──────────┘
                           ▼
                ┌─────────────────────┐
                │ 大脑 AI (GPT-4o):       │
                │ system prompt + 档案     │
                │ + 聊天记录 + 她的最新消息  │
                │ → 生成回复               │
                └──────────┬──────────┘
                           ▼
                  安全检查 + 预览到 TG
                       │
                  30秒无反对？
                       │ 是
                       ▼
                ┌─────────────────────┐
                │ 模拟延迟（60-300秒）     │
                │ 模拟真人思考时间          │
                └──────────┬──────────┘
                           ▼
                ┌─────────────────────┐
                │ 眼睛 AI: "找到输入框"    │
                │ → 坐标 → CDP 点击       │
                │ → CDP 逐字输入文本       │
                │ 眼睛 AI: "找到发送按钮"  │
                │ → 坐标 → CDP 点击       │
                └──────────┬──────────┘
                           ▼
                  推送通知到 Telegram
                  "✅ 已自动回复冰冰：..."
```

### 7.2 坐标操作示例

```python
# CDP 层面的点击操作（替代 JS querySelector + click）
async def click_at(ws, x: int, y: int):
    """通过 CDP 在指定坐标点击"""
    # mousePressed
    await cdp(ws, "Input.dispatchMouseEvent", {
        "type": "mousePressed",
        "x": x, "y": y,
        "button": "left",
        "clickCount": 1
    })
    # mouseReleased
    await cdp(ws, "Input.dispatchMouseEvent", {
        "type": "mouseReleased",
        "x": x, "y": y,
        "button": "left",
        "clickCount": 1
    })


# 输入文本（逐字符，模拟真人打字）
async def type_text(ws, text: str):
    """通过 CDP 逐字符输入文本"""
    for char in text:
        await cdp(ws, "Input.dispatchKeyEvent", {
            "type": "keyDown",
            "text": char
        })
        await cdp(ws, "Input.dispatchKeyEvent", {
            "type": "keyUp",
            "text": char
        })
        await asyncio.sleep(random.uniform(0.05, 0.15))  # 模拟打字速度
```

---

## 八、候选模型与框架对比

### 8.1 视觉模型（眼睛）

| 模型 | 参数 | VRAM (FP16) | 特点 | A6000 适配 |
|------|------|------------|------|-----------|
| **UI-TARS-1.5-7B** | 7B | ~17 GB | GUI 操作 SOTA，字节出品 | ✅ 推荐 |
| **Qwen2.5-VL-7B** | 7B | ~17 GB | 通用视觉理解更强，OCR 好 | ✅ 推荐 |
| **GUI-Actor-7B** | 7B | ~17 GB | 微软出品，坐标预测最准 | ✅ |
| ShowUI-2B | 2B | ~5 GB | 超轻量，可和大模型并跑 | ✅ |
| CogAgent-9B | 9B | ~29 GB | 清华出品，中英文 GUI | ✅ |
| Qwen3-VL-8B | 8.8B | ~18 GB | 最新，OCR 最强 | ✅ |
| Qwen2.5-VL-72B-AWQ | 72B | ~36 GB | 最强画质理解，但慢 | ⚠️ 勉强 |

### 8.2 对话模型（大脑）

| 服务 | 模型 | 中文聊天 | 恋爱审核 | 价格 |
|------|------|---------|---------|------|
| **OpenAI** | GPT-4o | 优秀 | ✅ 无审核 | $$  |
| **Anthropic** | Claude 4 | 优秀 | ✅ 无审核 | $$  |
| **DeepSeek** | V3 | 优秀 | ⚠️ 偶尔拦截 | $   |
| 月之暗面 | Kimi | 优秀 | ⚠️ 较宽松 | $$  |
| 阿里 | Qwen-Max | 优秀 | ⚠️ 中等审核 | $   |
| 字节 | 豆包-pro | 优秀 | ❌ 审核严 | $   |
| **本地** | Qwen2.5-7B | 良好 | ✅ 无审核 | 免费 |

### 8.3 浏览器自动化框架

| 框架 | 方式 | 本地模型 | 适合场景 |
|------|------|---------|---------|
| **browser-use** | Playwright + AI | ✅ via Ollama/vLLM | 最流行，50k+ star |
| **Skyvern** | 纯视觉优先 | ✅ via Ollama | 反检测能力强 |
| **Agent-S2** | 双层架构 | ✅ UI-TARS | 学术最强，ICLR 最佳论文 |
| 自研 CDP | 已有 cdp_core.py | ✅ | 完全可控 |

---

## 九、与现有代码方案的对比

| 维度 | 现在（JS 选择器） | 新方案（AI 视觉） |
|------|-----------------|-----------------|
| 添加新平台 | 写一整套 JS 脚本（500+ 行） | 换个 URL，AI 自己看 |
| 平台改版 | 选择器失效，需要重写 | 几乎不受影响 |
| sender 检测 | 计算气泡坐标（容易出 bug） | AI 直接"看"出来 |
| 消息提取 | 解析 DOM 文本节点 | AI 直接"读"出来 |
| 新功能 | 写代码 | 改 prompt |
| 图片/表情理解 | 做不到 | AI 能看懂图片/表情 |
| 应对反爬 | DOM 混淆就失效 | 视觉层不受影响 |
| 速度 | 毫秒级 | 每步 2-5 秒 |
| 成本 | 几乎为零 | 本地 GPU 电费 |
| 扩展性 | 低（每平台大量代码） | 高（同一套 AI 通吃） |

---

## 十、实施计划

### Phase 1: 视觉操作层（1-2 周）

```
目标：用 AI 视觉替代所有 JS 选择器

步骤：
1. A6000 安装 vLLM，部署 UI-TARS-1.5-7B
2. 编写 vision_agent.py — 封装截图→AI→坐标→点击流程
3. 实现核心操作：
   - scan_inbox()    — 截图识别新消息
   - open_chat()     — 点击进入对话
   - read_messages() — 读取聊天记录 + sender 判断
   - send_message()  — 输入文本 + 发送
4. 对接现有 CDP 层（cdp_core.py）
5. IG + TK 两个平台验证通过

验收标准：
- 能正确识别 IG/TK 收件箱的新消息
- 能自动点进对话、读取消息、发送回复
- 无需任何 JS 选择器
```

### Phase 2: 对话引擎（1-2 周）

```
目标：AI 生成自然、有策略的回复

步骤：
1. 设计联系人档案 schema
2. 实现关系阶段管理
3. 编写动态 system prompt 生成器
4. 对接 GPT-4o API（回复生成）
5. 实现聊天历史记忆（本地 JSON 或 SQLite）
6. 对接 Telegram Bot（预览 + 控制命令）

验收标准：
- 收到新消息 → AI 生成回复 → 推送到 TG 预览 → 自动发送
- 不同关系阶段生成不同风格的回复
- 记住之前聊过的内容
```

### Phase 3: 主动聊天 + 安全（1 周）

```
目标：AI 能主动发起对话 + 安全控制

步骤：
1. 实现主动聊天调度器（早安、关心、随机分享）
2. 实现回复延迟机制（不秒回）
3. 实现安全关键词拦截
4. 实现情绪检测 + 自动暂停
5. 实现每日报告推送
6. 完整 Telegram 命令集

验收标准：
- AI 能主动和 close 阶段的女生打招呼
- 敏感话题自动暂停
- 每日报告正常推送
```

### Phase 4: 扩展 + 优化（持续）

```
目标：支持更多平台 + 效果优化

步骤：
1. 小红书支持（同一套视觉 AI）
2. 回复质量调优（A/B 测试不同 prompt）
3. 关系阶段自动升级（AI 分析对话趋势）
4. 多模态理解（她发的图片/视频）
5. 语音消息支持（Whisper 转文字）
```

---

## 十一、目录结构（预期）

```
IG/
├── main.py                     # 入口 + 调度中心
├── config.py                   # 全局配置
├── cdp_core.py                 # CDP 底层通信（保留）
├── contacts.json               # 联系人档案
├── sync_state.json             # 同步状态
│
├── vision/                     # 新增：视觉 AI 层
│   ├── __init__.py
│   ├── agent.py                # VisionAgent 核心类
│   ├── vllm_client.py          # vLLM API 客户端
│   └── prompts.py              # 视觉识别 prompt 模板
│
├── brain/                      # 新增：对话引擎
│   ├── __init__.py
│   ├── chat_engine.py          # 回复生成引擎
│   ├── memory.py               # 聊天记忆管理
│   ├── relationship.py         # 关系阶段管理
│   ├── strategy.py             # 聊天策略（主动/被动）
│   ├── safety.py               # 安全拦截
│   └── prompts/                # prompt 模板
│       ├── system.py           # system prompt 模板
│       ├── reply.py            # 回复生成 prompt
│       └── proactive.py        # 主动聊天 prompt
│
├── platforms/                  # 平台适配（简化版）
│   ├── __init__.py
│   ├── base.py                 # 平台 Agent 基类
│   ├── instagram.py            # IG 平台配置
│   └── tiktok.py               # TK 平台配置
│
├── tg/                         # Telegram Bot
│   ├── __init__.py
│   ├── bot.py                  # Bot 主逻辑
│   ├── commands.py             # 命令处理
│   └── reports.py              # 每日报告
│
├── docs/
│   └── ai-vision-chat-plan.md  # 本文档
│
└── scripts/
    ├── start_vllm.sh           # 启动 vLLM 服务
    └── chrome_setup.sh         # 启动 Chrome
```

---

## 十二、环境要求

```
硬件：
  - NVIDIA A6000 (48GB VRAM) 或同级 GPU
  - 内存 32GB+
  - 磁盘 100GB+（模型权重）

软件：
  - Python 3.11+
  - CUDA 12.x + cuDNN
  - vLLM (pip install vllm)
  - Chrome + CDP (已有)
  - websockets, httpx, python-telegram-bot

模型下载：
  - UI-TARS-1.5-7B: huggingface-cli download ByteDance-Seed/UI-TARS-1.5-7B
  - Qwen2.5-7B-Chat: huggingface-cli download Qwen/Qwen2.5-7B-Instruct (备用)

API Key：
  - OpenAI (GPT-4o) 或 Anthropic (Claude) — 对话引擎
  - Telegram Bot Token — 控制界面
```

---

## 十三、关键风险与应对

| 风险 | 影响 | 应对 |
|------|------|------|
| AI 回复不自然 | 被识破是机器人 | prompt 调优 + 预览模式 + 风格变化 |
| 平台反自动化检测 | 账号被封 | 控制操作频率 + 随机延迟 + 模拟真人行为 |
| 中国 AI 审核 | 恋爱内容被拦截 | 用 GPT-4o/Claude，不走国内 AI |
| GPU 故障 | 视觉层不可用 | 回退到现有 JS 选择器方案（保留代码） |
| 敏感话题失控 | 社交风险 | 安全词检测 + 情绪检测 + 人工兜底 |

---

*文档版本 v1.0 | 2026-02-22 | 待确认后开始 Phase 1 实施*
