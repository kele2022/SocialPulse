# IG-TG Bot 测试策略

## 1. 概述

本文档定义了 IG-TG Bot 项目的完整测试策略——一个 Instagram 到 Telegram 的自动化系统，目前没有任何测试覆盖。策略涵盖测试分层、Mock 设计、逐模块测试用例、基础设施配置及 CI/CD 集成。

### 目标

- 业务逻辑模块实现 **80% 以上行覆盖率**，**I/O 模块 60% 以上**
- 捕获关键路径中的回归：消息去重、收件箱解析、通知推送
- 支持向多平台架构安全重构
- 所有测试在 60 秒内运行完毕，无外部依赖（无 Chrome、无 Telegram、无 OpenAI）

### 技术栈

| 工具 | 用途 |
|------|------|
| pytest | 测试运行器 |
| pytest-asyncio | 异步测试支持 |
| pytest-cov | 覆盖率报告 |
| unittest.mock / AsyncMock | Mock 框架 |
| freezegun | 时间模拟 |
| tmp_path（pytest 内置） | 临时文件隔离 |

---

## 2. 测试分层

```
+-------------------------------------------------+
|  端到端测试（手动 / 可选 CI）                      |  < 5%
|  使用接近真实的 Mock 运行完整编排器流程             |
+-------------------------------------------------+
|  集成测试                                         |  ~20%
|  模块间交互                                       |
|  例如 ig_monitor + contacts_db + tg_bot            |
+-------------------------------------------------+
|  单元测试                                         |  ~75%
|  单函数、单模块                                    |
|  纯逻辑 + Mock I/O                                |
+-------------------------------------------------+
```

### 2.1 单元测试（`tests/unit/`）

- 隔离测试单个函数
- Mock 所有外部 I/O：文件系统、WebSocket、HTTP API
- 重点关注：数据转换、去重逻辑、状态解析、时间计算

### 2.2 集成测试（`tests/integration/`）

- 测试模块边界：`ig_monitor` -> `contacts_db`，`tg_bot` -> `reply_queue` -> `ig_sender`
- 使用真实的 `contacts_db` 配合 `tmp_path` 文件隔离
- 仅 Mock 外部系统（CDP、Telegram API、OpenAI）

### 2.3 端到端测试（`tests/e2e/`）

- 完整的编排器启动/关闭周期
- 所有外部 API 均被 Mock，但内部连接是真实的
- 主要用于 CI/CD 冒烟测试

---

## 3. Mock 策略

### 3.1 CDP WebSocket Mock

CDP 是最复杂的 Mock 对象。真实系统通过 WebSocket 发送 JSON-RPC。

```python
# tests/conftest.py

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

class MockCDPWebSocket:
    """模拟 Chrome DevTools Protocol WebSocket。"""

    def __init__(self):
        self._responses = {}  # method -> response_factory
        self._js_responses = {}  # expression_substring -> return_value
        self._closed = False

    def on_cdp(self, method: str, response: dict):
        """为 CDP 方法注册预设响应。"""
        self._responses[method] = response

    def on_js(self, expression_contains: str, return_value):
        """为 JS 执行注册预设结果。"""
        self._js_responses[expression_contains] = return_value

    async def send(self, data: str):
        self._last_sent = json.loads(data)

    async def recv(self):
        msg = self._last_sent
        method = msg.get("method", "")
        msg_id = msg["id"]

        # 处理 Runtime.evaluate（JS 执行）
        if method == "Runtime.evaluate":
            expr = msg.get("params", {}).get("expression", "")
            for substr, val in self._js_responses.items():
                if substr in expr:
                    return json.dumps({
                        "id": msg_id,
                        "result": {"result": {"type": "string", "value": val}}
                    })
            return json.dumps({
                "id": msg_id,
                "result": {"result": {"type": "undefined"}}
            })

        # 处理其他 CDP 方法
        if method in self._responses:
            resp = self._responses[method]
            return json.dumps({"id": msg_id, "result": resp})

        return json.dumps({"id": msg_id, "result": {}})

    async def close(self):
        self._closed = True

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.close()
```

### 3.2 Telegram Bot API Mock

```python
@pytest.fixture
def mock_tg_app():
    """Mock python-telegram-bot Application。"""
    app = MagicMock()
    app.bot = AsyncMock()
    app.bot.send_message = AsyncMock()
    app.bot.delete_webhook = AsyncMock()
    app.bot.set_my_commands = AsyncMock()
    app.initialize = AsyncMock()
    app.start = AsyncMock()
    app.stop = AsyncMock()
    app.shutdown = AsyncMock()
    app.updater = MagicMock()
    app.updater.start_polling = AsyncMock()
    app.updater.stop = AsyncMock()
    return app
```

### 3.3 OpenAI API Mock

```python
@pytest.fixture
def mock_openai(monkeypatch):
    """Mock AsyncOpenAI 客户端。"""
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = '["Hey!", "What\'s up?", "Hi there"]'

    mock_client = AsyncMock()
    mock_client.chat.completions.create = AsyncMock(return_value=mock_response)

    monkeypatch.setattr("ai_suggest.AsyncOpenAI", lambda **kw: mock_client)
    return mock_client
```

### 3.4 文件系统隔离

```python
@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    """将 contacts_db 重定向到临时目录。"""
    db_path = str(tmp_path / "contacts.json")
    monkeypatch.setattr("contacts_db.DB_PATH", db_path)
    return db_path

@pytest.fixture
def isolated_state(tmp_path, monkeypatch):
    """将 last_state.json 重定向到临时目录。"""
    state_path = str(tmp_path / "last_state.json")
    monkeypatch.setitem(CONFIG, "last_state_path", state_path)
    return state_path

@pytest.fixture
def isolated_sync_state(tmp_path, monkeypatch):
    """将 sync_state.json 重定向到临时目录。"""
    sync_path = str(tmp_path / "sync_state.json")
    monkeypatch.setattr("ig_deep_sync._SYNC_STATE_PATH", sync_path)
    monkeypatch.setitem(CONFIG, "sync_state_path", sync_path)
    return sync_path
```

---

## 4. 逐模块测试用例

### 4.1 config.py

| 函数 / 区域 | 场景 | 预期结果 | 优先级 |
|------|----------|-----------------|----------|
| CONFIG 字典 | 无 .env 时的默认值 | 所有键存在且有默认值 | P0 |
| CONFIG 字典 | CDP_PORT 的整型转换 | `cdp_port` 为 int 类型 | P1 |
| CONFIG 字典 | 缺少环境变量 | 回退到默认值，不崩溃 | P1 |

### 4.2 contacts_db.py

| 函数 | 场景 | 预期结果 | 优先级 |
|----------|----------|-----------------|----------|
| `message_fingerprint` | 相同发送者+内容+分钟 | 相同哈希值 | P0 |
| `message_fingerprint` | 不同分钟区间 | 不同哈希值 | P0 |
| `message_fingerprint` | 空时间戳 | 稳定哈希值（不崩溃） | P1 |
| `add_contact` | 新联系人 | 返回联系人字典，持久化到文件 | P0 |
| `add_contact` | 重复用户名 | 返回已有记录，不覆盖 | P0 |
| `update_contact` | 更新已有字段 | 字段已更新，`updated_at` 刷新 | P0 |
| `update_contact` | 不存在的联系人 | 返回 None | P1 |
| `delete_contact` | 已有联系人 | 返回 True，从文件中移除 | P0 |
| `delete_contact` | 不存在的联系人 | 返回 False | P1 |
| `get_contact` | 已有记录 + 旧模式（缺少字段） | `_ensure_fields` 填充默认值 | P0 |
| `get_contact` | 不存在 | 返回 None | P1 |
| `contact_exists` | 存在 / 不存在 | True / False | P2 |
| `list_contacts` | 按分类筛选 | 仅返回匹配项 | P1 |
| `list_contacts` | 按标签筛选 | 仅返回匹配项 | P1 |
| `search_contacts` | 关键词在用户名中 | 找到 | P1 |
| `search_contacts` | 关键词在备注中（不区分大小写） | 找到 | P1 |
| `add_message` | 新消息 | 存储并带指纹，返回消息字典 | P0 |
| `add_message` | 重复指纹（去重） | 返回 None，不存储 | P0 |
| `add_message` | 联系人不存在时自动创建 | 联系人已创建，消息已存储 | P0 |
| `add_message` | 超过 MAX_MESSAGES (500) | 最旧消息被裁剪 | P0 |
| `get_messages` | limit 参数 | 返回最近 N 条消息 | P1 |
| `get_known_fingerprints` | 返回指纹集合 | 正确的集合，排除空字符串 | P1 |
| `get_latest_message` | 有消息 / 无消息 | 最后一条 / None | P1 |
| `get_stats` | 多个联系人和分类 | 正确的计数 | P2 |
| `get_due_contacts` | interest=none | 跳过（不在结果中） | P0 |
| `get_due_contacts` | 已超过间隔时间 | 包含在结果中 | P0 |
| `get_due_contacts` | 最近已提醒（< 30分钟） | 跳过 | P0 |
| `get_due_contacts` | 从未联系过（无时间戳） | 立即到期 | P0 |
| `_save` | 原子写入 | 临时文件重命名，权限 0o600 | P1 |
| `_ensure_fields` | 旧联系人缺少新字段 | 所有默认值已填充 | P1 |

### 4.3 cdp_core.py

| 函数 | 场景 | 预期结果 | 优先级 |
|----------|----------|-----------------|----------|
| `next_id` | 连续调用 | 单调递增 | P2 |
| `cdp` | 正常请求/响应 | 正确提取结果 | P0 |
| `cdp` | CDP 错误响应 | 抛出 RuntimeError | P0 |
| `cdp` | 等待响应超时 | 抛出 asyncio.TimeoutError | P0 |
| `cdp` | 忽略事件消息，等待匹配 id | 正确的结果 | P1 |
| `js` | 正常 JS 执行 | 返回值 | P0 |
| `js` | JS 异常 | 抛出 RuntimeError | P0 |
| `js_with_args` | 安全参数传递 | 正确的结果，无注入风险 | P0 |
| `nav` | 导航 + 等待 | 调用了 CDP Page.navigate，执行了 sleep | P1 |
| `screenshot` | 截图并保存 | 文件已写入，返回路径 | P1 |
| `dismiss_popups` | 发现弹窗 | 执行点击 | P2 |
| `dismiss_popups` | 无弹窗 | 不报错 | P2 |
| `check_login` | 已登录 | 返回 True | P1 |
| `check_login` | 未登录（登录页） | 返回 False | P1 |
| `ensure_chrome` | 已在运行 | 立即返回 True | P1 |
| `ensure_chrome` | 未运行，脚本存在 | 启动 Chrome，返回 True | P1 |
| `ensure_chrome` | 脚本不存在 | 返回 False | P1 |
| `connect` | 正常连接 | 返回 WebSocket 对象 | P1 |
| `acquire_lock` / `release_lock` | 串行访问 | 锁正确获取/释放 | P1 |

### 4.4 ig_monitor.py

| 函数 | 场景 | 预期结果 | 优先级 |
|----------|----------|-----------------|----------|
| `scrape_inbox` | 有效 JS 结果（JSON 数组） | 解析出会话列表 | P0 |
| `scrape_inbox` | JS 返回空结果 | 返回 [] | P0 |
| `scrape_inbox` | JS 返回无效 JSON | 返回 []，记录错误日志 | P1 |
| `scrape_inbox` | JS 执行异常 | 返回 []，截图 | P1 |
| `scroll_inbox_down` | 滚动成功 | 返回 "scrolled" | P1 |
| `scroll_inbox_down` | 已到底部 | 返回 "at_bottom" | P1 |
| `scroll_inbox_down` | 未找到容器 | 返回 "no_container" | P1 |
| `scrape_inbox_full` | 无需滚动（全部可见） | 返回初始批次 | P1 |
| `scrape_inbox_full` | 滚动 3 次，按 display_name 去重 | 合并唯一会话 | P0 |
| `scrape_inbox_full` | 连续 2 次空滚动 | 提前停止 | P1 |
| `scrape_inbox_full` | 达到 max_scrolls | 在限制处停止 | P1 |
| `load_last_state` | 文件存在，有效 JSON | 返回状态字典 | P1 |
| `load_last_state` | 文件不存在 | 返回空状态 | P1 |
| `load_last_state` | 损坏的 JSON | 返回空状态 | P1 |
| `save_state` | 正常保存 | 原子写入，结构正确 | P1 |
| `detect_new_messages` | 来自"对方"的新会话 | 检测为 new_conversation | P0 |
| `detect_new_messages` | 来自"我"的新会话 | 未检测到（自己发送的） | P0 |
| `detect_new_messages` | 消息变更，发送者=对方 | 检测为 new_message | P0 |
| `detect_new_messages` | 消息变更，发送者=我 | 未检测到 | P0 |
| `detect_new_messages` | 无变化 | 空列表 | P1 |
| `check_for_new` | 完整正常流程 | 返回新消息，状态已保存 | P0 |
| `check_for_new` | Chrome 未运行 | 结果中包含错误 | P1 |
| `check_for_new` | 未登录 | login_ok=False，设置错误 | P1 |

### 4.5 ig_deep_sync.py

| 函数 | 场景 | 预期结果 | 优先级 |
|----------|----------|-----------------|----------|
| `parse_thread_messages` | 有效 JS 结果 | 解析出消息列表，过滤 date_separator | P0 |
| `parse_thread_messages` | 空/无效 JS 结果 | 返回 [] | P1 |
| `get_thread_id_from_url` | URL 包含 /direct/t/12345/ | 返回 "12345" | P1 |
| `get_thread_id_from_url` | URL 中无 thread id | 返回 "" | P1 |
| `click_conversation` | 找到并点击 | 返回 True | P1 |
| `click_conversation` | 滚动后仍未找到 | 返回 False | P1 |
| `scroll_up` | 滚动成功 | 返回 True | P1 |
| `scroll_up` | 已到顶部 | 返回 False | P1 |
| `sync_conversation` | 正常流程，找到断点 | success=True，found_breakpoint=True | P0 |
| `sync_conversation` | 达到最大滚动次数 | 停止，存储部分数据 | P1 |
| `sync_conversation` | 达到超时时间 | 停止，存储部分数据 | P1 |
| `sync_conversation` | 达到最大消息数 | 停止，存储已收集数据 | P1 |
| `sync_conversation` | 点击失败 | 设置错误，success=False | P1 |
| `sync_conversation` | 抓取过程中异常 | 尝试保存部分数据 | P1 |
| `load_sync_state` | 文件存在 | 返回状态 | P1 |
| `load_sync_state` | 文件不存在 | 返回默认值 | P1 |
| `save_sync_state` | 原子写入 | 文件正确写入 | P1 |
| `determine_run_mode` | 无上次同步记录 | 返回 "first_run" | P0 |
| `determine_run_mode` | 上次同步 < 30 分钟前 | 返回 "normal" | P0 |
| `determine_run_mode` | 上次同步 2-24 小时前 | 返回 "recovery_light" | P0 |
| `determine_run_mode` | 上次同步 > 24 小时前 | 返回 "recovery_deep" | P0 |
| `determine_run_mode` | 无效时间戳 | 返回 "first_run" | P1 |
| `first_run_sync` | 同步 N 个会话 | 返回计数，保存状态 | P1 |
| `recovery_sync` | 同步已变更会话 | 返回计数，保存状态 | P1 |

### 4.6 ig_sender.py

| 函数 | 场景 | 预期结果 | 优先级 |
|----------|----------|-----------------|----------|
| `find_and_click_contact` | 精确匹配 | success=True，匹配到名字 | P0 |
| `find_and_click_contact` | 部分匹配 | success=True，partial=True | P1 |
| `find_and_click_contact` | 未找到 | success=False，返回可用名字列表 | P0 |
| `send_message` | 找到文本框 | 文本已插入 + 已发送 Enter 键 | P0 |
| `send_message` | 未找到输入框 | error="Message input not found" | P0 |
| `send_via_profile` | 存在消息按钮 | 消息已发送 | P1 |
| `send_via_profile` | 无消息按钮 | 返回错误 | P1 |
| `reply_to` | 通过收件箱的正常流程 | success=True，消息已记录 | P0 |
| `reply_to` | 不在收件箱中，通过主页 | success=True，via="profile" | P1 |
| `reply_to` | 两种方式都失败 | success=False，已截图 | P0 |
| `reply_to` | 异常 | success=False，已记录错误日志 | P1 |

### 4.7 tg_bot.py

| 函数 | 场景 | 预期结果 | 优先级 |
|----------|----------|-----------------|----------|
| `_escape_md` | 特殊字符 | 全部正确转义 | P1 |
| `_auth_check` | 正确的 chat_id | 返回 True | P0 |
| `_auth_check` | 错误的 chat_id | 返回 False | P0 |
| `_make_callback_id` | 正常调用 | UUID 存入映射表 | P1 |
| `_make_callback_id` | 超过 500 条 | 最旧的被淘汰 | P1 |
| `notify_new_message` | 有建议回复 | 消息 + 建议按钮已发送 | P0 |
| `notify_new_message` | 无建议回复 | 消息 + 仅自定义按钮 | P0 |
| `cmd_status` | 已授权 | 统计消息已发送 | P1 |
| `cmd_status` | 未授权 | 无响应 | P1 |
| `cmd_contacts` | 有联系人 | 列表已发送 | P1 |
| `cmd_contacts` | 为空 | 发送"无联系人"消息 | P1 |
| `cmd_reply` | 有效参数 | 队列已填充，已发送确认 | P0 |
| `cmd_reply` | 缺少参数 | 显示用法说明 | P1 |
| `cmd_mark` | 有效兴趣等级 | 联系人已更新，已发送确认 | P1 |
| `cmd_mark` | 无效等级 | 错误消息 | P1 |
| `cmd_stage` | 有效阶段 | 联系人已更新，间隔已同步 | P1 |
| `cmd_stage` | 无效阶段 | 错误消息 | P1 |
| `cmd_relationship` | 指定联系人 | 显示详细面板 | P1 |
| `cmd_relationship` | 无参数（概览） | 显示分组列表 | P1 |
| `handle_callback` | action=reply | 队列已填充，消息已编辑 | P0 |
| `handle_callback` | action=custom | 设置待回复状态 | P0 |
| `handle_callback` | action=proactive_send | 队列已填充，last_proactive_at 已更新 | P1 |
| `handle_callback` | action=proactive_later | last_reminded_at 已更新 | P1 |
| `handle_callback` | action=proactive_skip | last_proactive_at 已更新 | P1 |
| `handle_callback` | 过期回调（不在映射表中） | 显示"已过期"消息 | P1 |
| `handle_callback` | 未授权 | 回答"未授权" | P1 |
| `handle_text` | 处于自定义回复状态 | 队列已填充，状态已清除 | P0 |
| `handle_text` | 不在自定义回复状态 | 无操作 | P1 |
| `create_app` | 正常创建 | 所有处理器已注册 | P2 |
| `notify_proactive_reminder` | 有开场白 | 完整提醒 + 按钮已发送 | P1 |

### 4.8 ai_suggest.py

| 函数 | 场景 | 预期结果 | 优先级 |
|----------|----------|-----------------|----------|
| `get_suggestions` | API 密钥缺失 | 返回 [] | P0 |
| `get_suggestions` | 正常响应（JSON 数组） | 解析出建议（最多 3 条） | P0 |
| `get_suggestions` | 响应包含 markdown 代码块 | 提取 JSON | P1 |
| `get_suggestions` | API 超时（> 10 秒） | 返回 [] | P0 |
| `get_suggestions` | API 错误 | 返回 [] | P0 |
| `get_suggestions` | 带 relationship_stage | 提示词中注入阶段提示 | P1 |
| `get_suggestions` | 带对话历史 | 提示词中格式化历史 | P1 |
| `get_suggestions` | 建议 > 100 字符 | 截断 | P1 |
| `_parse_json_list` | 有效 JSON 数组 | 解析列表 | P1 |
| `_parse_json_list` | Markdown 包裹的 JSON | 提取并解析 | P1 |
| `_parse_json_list` | 无效 JSON | 返回 [] | P1 |
| `_parse_json_list` | 条目 > 150 字符 | 截断 | P2 |
| `get_proactive_opener` | API 密钥缺失 | 返回 [] | P0 |
| `get_proactive_opener` | 正常响应 | 返回 3 条开场白 | P0 |
| `get_proactive_opener` | 超时 | 返回 [] | P1 |
| `get_proactive_opener` | 使用阶段特定提示词 | 正确的阶段指令 | P1 |
| `analyze_relationship` | API 密钥缺失 | 返回默认值 | P0 |
| `analyze_relationship` | 无历史记录 | 返回默认值 | P0 |
| `analyze_relationship` | 有效响应 | 解析出 interest+stage | P0 |
| `analyze_relationship` | 响应中 interest 值无效 | 标准化为 "none" | P1 |
| `analyze_relationship` | API 错误 | 返回默认值 | P1 |

### 4.9 relationship.py

| 函数 | 场景 | 预期结果 | 优先级 |
|----------|----------|-----------------|----------|
| `get_stage_info` | 有效阶段（new/flirting/dating） | 正确的配置字典 | P0 |
| `get_stage_info` | 无效阶段 | 返回 "new" 的默认值 | P0 |
| `get_time_context` | 周一 9 点 | "工作日 早上" | P1 |
| `get_time_context` | 周六 20:00 | "周末 晚上" | P1 |
| `get_time_context` | 周五 19:00 | "周五晚上 晚上" | P1 |
| `get_time_context` | 午夜 | "工作日 深夜"（或周末） | P1 |
| `format_last_chat_ago` | 无 last_chat | "从未聊过" | P0 |
| `format_last_chat_ago` | 30 分钟前 | "刚刚" | P0 |
| `format_last_chat_ago` | 5 小时前 | "5小时前" | P0 |
| `format_last_chat_ago` | 3 天前 | "3天前" | P0 |
| `format_last_chat_ago` | 无效时间戳 | "未知" | P1 |
| `get_last_chat_summary` | 有消息，内容 < 40 字 | 完整内容引用 | P1 |
| `get_last_chat_summary` | 有消息，内容 > 40 字 | 截断 + "..." | P1 |
| `get_last_chat_summary` | 无消息 | "暂无聊天记录" | P1 |
| `check_due_contacts` | 有到期联系人 | 返回包含 stage_info 的列表 | P0 |
| `check_due_contacts` | 无到期联系人 | 返回 [] | P1 |
| `generate_proactive_opener` | 正常 | 从 ai_suggest 返回开场白 | P1 |
| `generate_proactive_opener` | AI 失败 | 返回 [] | P1 |

### 4.10 orchestrator.py

| 函数 | 场景 | 预期结果 | 优先级 |
|----------|----------|-----------------|----------|
| `init_relationships` | 版本文件存在 | 跳过分析 | P1 |
| `init_relationships` | 首次运行，联系人有消息 | 调用 AI，联系人已更新 | P1 |
| `init_relationships` | 所有联系人已初始化 | 创建版本文件，不调用 AI | P1 |
| `poll_once` | Chrome 失败 | 向 TG 发送错误通知 | P1 |
| `poll_once` | 发现新消息 | AI 建议 + TG 通知 | P0 |
| `poll_once` | 已启用深度同步 | 为新消息触发同步 | P1 |
| `poll_once` | 登录过期 | 登录错误通知 | P1 |
| `reply_consumer` | 队列中有消息 | 调用 ig_sender.reply_to | P0 |
| `reply_consumer` | 回复成功 | 向 TG 发送成功通知 | P0 |
| `reply_consumer` | 回复失败 | 向 TG 发送错误通知 | P1 |
| `polling_loop` | 错误次数 >= max_retries | 120 秒退避 | P1 |
| `polling_loop` | 正常轮询 | 基于抖动的等待 | P2 |
| `relationship_loop` | 发现到期联系人 | 通过 TG 发送提醒 | P1 |
| `relationship_loop` | 无到期联系人 | 无操作，等待间隔 | P2 |
| `main` | 启动 + 关闭 | 干净的生命周期 | P1 |
| `main` | first_run 模式 | 调用 first_run_sync | P1 |
| `main` | recovery 模式 | 调用 recovery_sync | P1 |

---

## 5. 测试基础设施

### 5.1 目录结构

```
tests/
  conftest.py              # 共享 fixtures
  unit/
    test_contacts_db.py
    test_cdp_core.py
    test_ig_monitor.py
    test_ig_deep_sync.py
    test_ig_sender.py
    test_tg_bot.py
    test_ai_suggest.py
    test_relationship.py
    test_config.py
  integration/
    test_monitor_pipeline.py    # ig_monitor + contacts_db
    test_reply_pipeline.py      # tg_bot -> reply_queue -> ig_sender
    test_deep_sync_pipeline.py  # ig_deep_sync + contacts_db
    test_relationship_flow.py   # relationship + contacts_db + ai_suggest
  e2e/
    test_orchestrator.py
  fixtures/
    dom_snapshots/
      inbox_3_conversations.json
      inbox_empty.json
      thread_messages_10.json
      thread_messages_media.json
    api_responses/
      openai_suggestions.json
      openai_relationship_analysis.json
      openai_proactive_opener.json
```

### 5.2 conftest.py

```python
"""IG-TG Bot 测试的共享 fixtures。"""

import asyncio
import json
import os
import sys
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# 确保项目根目录在 sys.path 中
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# 异步事件循环
# ============================================================

@pytest.fixture
def event_loop():
    """为每个测试创建新的事件循环。"""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


# ============================================================
# 文件系统隔离
# ============================================================

@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    """将 contacts_db.DB_PATH 重定向到临时文件。"""
    db_path = str(tmp_path / "contacts.json")
    monkeypatch.setattr("contacts_db.DB_PATH", db_path)
    return db_path


@pytest.fixture
def isolated_state(tmp_path, monkeypatch):
    """将 last_state.json 重定向到临时目录。"""
    from config import CONFIG
    state_path = str(tmp_path / "last_state.json")
    monkeypatch.setitem(CONFIG, "last_state_path", state_path)
    return state_path


@pytest.fixture
def isolated_sync_state(tmp_path, monkeypatch):
    """将 sync_state.json 重定向到临时目录。"""
    sync_path = str(tmp_path / "sync_state.json")
    monkeypatch.setattr("ig_deep_sync._SYNC_STATE_PATH", sync_path)
    return sync_path


@pytest.fixture
def isolated_screenshots(tmp_path, monkeypatch):
    """将截图目录重定向到临时目录。"""
    from config import CONFIG
    shot_dir = str(tmp_path / "screenshots")
    os.makedirs(shot_dir, exist_ok=True)
    monkeypatch.setitem(CONFIG, "screenshot_dir", shot_dir)
    return shot_dir


# ============================================================
# CDP WebSocket Mock
# ============================================================

class MockCDPWebSocket:
    """模拟 Chrome DevTools Protocol WebSocket。

    用法：
        ws = MockCDPWebSocket()
        ws.on_js("document.querySelector", "found")
        result = await cdp_core.js(ws, "document.querySelector('nav')")
        assert result == "found"
    """

    def __init__(self):
        self._responses = {}
        self._js_responses = {}
        self._sent = []
        self._closed = False

    def on_cdp(self, method: str, response: dict):
        self._responses[method] = response

    def on_js(self, expression_contains: str, return_value):
        self._js_responses[expression_contains] = return_value

    async def send(self, data: str):
        self._last_sent = json.loads(data)
        self._sent.append(self._last_sent)

    async def recv(self):
        msg = self._last_sent
        method = msg.get("method", "")
        msg_id = msg["id"]

        if method == "Runtime.evaluate":
            expr = msg.get("params", {}).get("expression", "")
            for substr, val in self._js_responses.items():
                if substr in expr:
                    if isinstance(val, bool):
                        return json.dumps({
                            "id": msg_id,
                            "result": {"result": {"type": "boolean", "value": val}}
                        })
                    return json.dumps({
                        "id": msg_id,
                        "result": {"result": {"type": "string", "value": val}}
                    })
            return json.dumps({
                "id": msg_id,
                "result": {"result": {"type": "undefined"}}
            })

        if method == "Runtime.callFunctionOn":
            return json.dumps({
                "id": msg_id,
                "result": {"result": {"type": "string", "value": None}}
            })

        if method in self._responses:
            return json.dumps({"id": msg_id, "result": self._responses[method]})

        if method == "Page.captureScreenshot":
            import base64
            fake_png = base64.b64encode(b"fake-png-data").decode()
            return json.dumps({"id": msg_id, "result": {"data": fake_png}})

        return json.dumps({"id": msg_id, "result": {}})

    async def close(self):
        self._closed = True

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.close()


@pytest.fixture
def mock_ws():
    """提供一个全新的 MockCDPWebSocket。"""
    return MockCDPWebSocket()


# ============================================================
# Telegram Mock
# ============================================================

@pytest.fixture
def mock_tg_app():
    """Mock python-telegram-bot Application。"""
    app = MagicMock()
    app.bot = AsyncMock()
    app.bot.send_message = AsyncMock()
    app.bot.delete_webhook = AsyncMock()
    app.bot.set_my_commands = AsyncMock()
    app.initialize = AsyncMock()
    app.start = AsyncMock()
    app.stop = AsyncMock()
    app.shutdown = AsyncMock()
    app.updater = MagicMock()
    app.updater.start_polling = AsyncMock()
    app.updater.stop = AsyncMock()
    return app


def make_tg_update(chat_id="12345", text="", args=None, callback_data=None):
    """Telegram Update 对象的工厂方法。

    返回 (update, context) 元组，用于处理器测试。
    """
    update = MagicMock()
    update.effective_chat = MagicMock()
    update.effective_chat.id = int(chat_id)

    context = MagicMock()
    context.args = args or []
    context.application = MagicMock()
    context.application.bot = AsyncMock()

    if callback_data is not None:
        update.callback_query = MagicMock()
        update.callback_query.answer = AsyncMock()
        update.callback_query.edit_message_text = AsyncMock()
        update.callback_query.data = callback_data
        update.callback_query.message = MagicMock()
        update.callback_query.message.message_id = 1
        update.callback_query.message.chat_id = int(chat_id)
    else:
        update.message = MagicMock()
        update.message.reply_text = AsyncMock()
        update.message.text = text

    return update, context


# ============================================================
# OpenAI Mock
# ============================================================

@pytest.fixture
def mock_openai(monkeypatch):
    """Mock AsyncOpenAI，支持可配置响应。"""
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = '["回复1", "回复2", "回复3"]'

    mock_client = AsyncMock()
    mock_client.chat.completions.create = AsyncMock(return_value=mock_response)

    monkeypatch.setattr("ai_suggest.AsyncOpenAI", lambda **kw: mock_client)
    return mock_client, mock_response


# ============================================================
# 配置覆盖
# ============================================================

@pytest.fixture
def test_config(monkeypatch):
    """覆盖 CONFIG 值用于测试。"""
    from config import CONFIG
    overrides = {
        "tg_chat_id": "12345",
        "tg_bot_token": "test-token",
        "openai_api_key": "test-key",
        "openai_model": "gpt-4o-mini",
        "check_interval": 1,
        "max_retries": 3,
        "retry_delay": 1,
        "deep_sync_enabled": False,
        "deep_sync_max_scrolls": 2,
        "deep_sync_scroll_wait_min": 0.01,
        "deep_sync_scroll_wait_max": 0.02,
        "deep_sync_between_chats_min": 0.01,
        "deep_sync_between_chats_max": 0.02,
        "deep_sync_timeout": 5,
    }
    for k, v in overrides.items():
        monkeypatch.setitem(CONFIG, k, v)
    return CONFIG


# ============================================================
# 测试数据工厂
# ============================================================

def make_contact(
    username="testuser",
    display_name=None,
    category="friend",
    interest_level="none",
    relationship_stage="new",
    message_count=0,
    last_chat_at="",
    proactive_interval_hours=72,
):
    """联系人字典的工厂方法，匹配 contacts_db 模式。"""
    now = datetime.now().isoformat()
    return {
        "ig_username": username,
        "display_name": display_name or username,
        "nickname": "",
        "notes": "",
        "tags": [],
        "category": category,
        "avatar_url": "",
        "created_at": now,
        "updated_at": now,
        "last_chat_at": last_chat_at,
        "message_count": message_count,
        "messages": [],
        "interest_level": interest_level,
        "relationship_stage": relationship_stage,
        "last_proactive_at": "",
        "proactive_interval_hours": proactive_interval_hours,
        "platform": "instagram",
        "last_reminded_at": "",
    }


def make_message(sender="them", content="Hello", timestamp=None):
    """消息字典的工厂方法。"""
    ts = timestamp or datetime.now().isoformat()
    import contacts_db
    fp = contacts_db.message_fingerprint(sender, content, ts)
    return {
        "id": fp,
        "sender": sender,
        "content": content,
        "type": "text",
        "timestamp": ts,
        "fingerprint": fp,
        "sync_source": "test",
    }


def make_conversation(display_name="Alice", last_message="Hey", snippet_sender="them"):
    """收件箱会话字典的工厂方法（ig_monitor 输出）。"""
    return {
        "display_name": display_name,
        "last_message": last_message,
        "snippet_sender": snippet_sender,
        "relative_time": "5分钟",
        "thread_url": display_name,
        "thread_id": "",
    }
```

### 5.3 DOM 快照 Fixtures

存储预录制的 DOM 抓取结果，用于确定性测试。

`tests/fixtures/dom_snapshots/inbox_3_conversations.json`：
```json
[
    {
        "display_name": "Alice",
        "last_message": "明天见",
        "snippet_sender": "them",
        "relative_time": "5分钟",
        "thread_url": "Alice",
        "thread_id": "1001"
    },
    {
        "display_name": "Bob",
        "last_message": "OK",
        "snippet_sender": "me",
        "relative_time": "1小时",
        "thread_url": "Bob",
        "thread_id": "1002"
    },
    {
        "display_name": "Carol",
        "last_message": "在吗",
        "snippet_sender": "them",
        "relative_time": "2小时",
        "thread_url": "Carol",
        "thread_id": "1003"
    }
]
```

`tests/fixtures/dom_snapshots/thread_messages_10.json`：
```json
[
    {"position": 0, "type": "text", "content": "Hey", "sender": "them", "time_raw": "今天"},
    {"position": 1, "type": "text", "content": "Hi there!", "sender": "me", "time_raw": "今天"},
    {"position": 2, "type": "text", "content": "What's up?", "sender": "them", "time_raw": "今天"},
    {"position": 3, "type": "text", "content": "Not much, you?", "sender": "me", "time_raw": "今天"},
    {"position": 4, "type": "text", "content": "Same here", "sender": "them", "time_raw": "今天"},
    {"position": 5, "type": "media", "content": "[图片]", "sender": "them", "time_raw": "今天"},
    {"position": 6, "type": "text", "content": "Nice pic!", "sender": "me", "time_raw": "今天"},
    {"position": 7, "type": "text", "content": "Thanks!", "sender": "them", "time_raw": "今天"},
    {"position": 8, "type": "text", "content": "See you later", "sender": "me", "time_raw": "今天"},
    {"position": 9, "type": "text", "content": "Bye!", "sender": "them", "time_raw": "今天"}
]
```

---

## 6. pytest 配置

### 6.1 pyproject.toml

```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
asyncio_mode = "auto"
python_files = "test_*.py"
python_classes = "Test*"
python_functions = "test_*"
addopts = [
    "-v",
    "--tb=short",
    "--strict-markers",
    "-x",                  # 开发时遇到第一个失败即停止
]
markers = [
    "slow: 标记为慢速测试（使用 '-m \"not slow\"' 排除）",
    "integration: 集成测试",
    "e2e: 端到端测试",
]
filterwarnings = [
    "ignore::DeprecationWarning",
]

[tool.coverage.run]
source = ["."]
omit = [
    "tests/*",
    "docs/*",
    "logs/*",
    "screenshots/*",
    ".env",
]

[tool.coverage.report]
show_missing = true
skip_empty = true
fail_under = 60
exclude_lines = [
    "pragma: no cover",
    "if __name__",
    "def __repr__",
    "raise NotImplementedError",
    "pass",
    "\\.\\.\\.",
]
```

### 6.2 测试依赖

添加到 `requirements-dev.txt`：

```
pytest>=8.0
pytest-asyncio>=0.23
pytest-cov>=5.0
freezegun>=1.3
```

---

## 7. 覆盖率目标

| 模块 | 目标 | 理由 |
|--------|--------|-----------|
| contacts_db.py | 90% | 核心数据层，纯逻辑，易于测试 |
| relationship.py | 90% | 纯逻辑，时间计算 |
| ai_suggest.py | 85% | API Mock + 降级路径 |
| tg_bot.py | 80% | 处理器逻辑，回调状态机 |
| ig_monitor.py | 75% | 检测逻辑可测试；CDP 调用已 Mock |
| ig_deep_sync.py | 70% | 复杂异步流程，滚动逻辑 |
| ig_sender.py | 70% | CDP 交互较多 |
| cdp_core.py | 65% | WebSocket/HTTP Mock，部分分支较难覆盖 |
| orchestrator.py | 60% | 集成较重，异步生命周期 |
| config.py | 50% | 主要是静态字典，环境变量加载 |
| **总计** | **75%** | |

---

## 8. 关键路径测试优先级

以下是保护最关键业务逻辑的最高优先级测试场景。请优先实现这些。

### 第一梯队 -- 任何重构前必须具备（P0）

1. **消息指纹去重**（`contacts_db.message_fingerprint` + `add_message` 去重）
   - 防止重复通知。此处的 Bug = 垃圾消息轰炸。

2. **新消息检测**（`ig_monitor.detect_new_messages`）
   - 核心价值主张。误报 = 垃圾消息；漏报 = 遗漏消息。

3. **回调分发**（`tg_bot.handle_callback` + 回复队列）
   - 面向用户的交互。分发错误 = 将错误消息发给错误的人。

4. **AI 建议降级**（`ai_suggest.get_suggestions` 无 API 密钥 / 超时场景）
   - OpenAI 不可用时系统不能崩溃。

5. **权限检查**（`tg_bot._auth_check`）
   - 安全边界。未授权用户不能控制机器人。

### 第二梯队 -- 对可靠性很重要（P1）

6. 到期联系人检测（`contacts_db.get_due_contacts`）
7. 关系阶段信息（`relationship.get_stage_info`，`format_last_chat_ago`）
8. 深度同步断点检测（`ig_deep_sync.sync_conversation` 断点逻辑）
9. 收件箱抓取错误处理（`ig_monitor.scrape_inbox` 边缘情况）
10. 回复流程端到端（`ig_sender.reply_to` 成功 + 降级）

### 第三梯队 -- 锦上添花（P2）

11. 编排器启动模式（`determine_run_mode`）
12. 消息数量限制（MAX_MESSAGES = 500 裁剪）
13. 回调映射表淘汰（OrderedDict 清理）
14. 时间上下文生成（`relationship.get_time_context`）

---

## 9. CI/CD 集成

### 9.1 GitHub Actions 工作流

`.github/workflows/test.yml`：

```yaml
name: Tests

on:
  push:
    branches: [main]
  pull_request:
    branches: [main]

jobs:
  test:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        python-version: ["3.11", "3.12"]

    steps:
      - uses: actions/checkout@v4

      - name: 设置 Python ${{ matrix.python-version }}
        uses: actions/setup-python@v5
        with:
          python-version: ${{ matrix.python-version }}

      - name: 安装依赖
        run: |
          python -m pip install --upgrade pip
          pip install -r requirements.txt
          pip install -r requirements-dev.txt

      - name: 运行单元测试并生成覆盖率报告
        run: |
          pytest tests/unit/ \
            --cov=. \
            --cov-report=xml \
            --cov-report=term-missing \
            -v

      - name: 运行集成测试
        run: |
          pytest tests/integration/ -v -m integration

      - name: 上传覆盖率到 Codecov
        if: matrix.python-version == '3.12'
        uses: codecov/codecov-action@v4
        with:
          files: coverage.xml
          fail_ci_if_error: false

  lint:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install ruff
      - run: ruff check .
```

### 9.2 质量门禁

| 门禁 | 阈值 | 强制措施 |
|------|-----------|-------------|
| 单元测试通过 | 100% | CI 阻止合并 |
| 集成测试通过 | 100% | CI 阻止合并 |
| 行覆盖率 | >= 60% | pyproject.toml 中的 `fail_under` |
| 无新增安全告警 | 0 | ruff 规则 |

---

## 10. 示例测试代码

### 10.1 contacts_db 单元测试

```python
# tests/unit/test_contacts_db.py

import pytest
from datetime import datetime, timedelta
import contacts_db


class TestMessageFingerprint:
    def test_same_input_same_hash(self):
        fp1 = contacts_db.message_fingerprint("alice", "hello", "2026-02-10T22:15:30")
        fp2 = contacts_db.message_fingerprint("alice", "hello", "2026-02-10T22:15:45")
        assert fp1 == fp2  # 同一分钟区间

    def test_different_minute_different_hash(self):
        fp1 = contacts_db.message_fingerprint("alice", "hello", "2026-02-10T22:15:30")
        fp2 = contacts_db.message_fingerprint("alice", "hello", "2026-02-10T22:16:30")
        assert fp1 != fp2

    def test_different_sender_different_hash(self):
        fp1 = contacts_db.message_fingerprint("alice", "hello", "2026-02-10T22:15:00")
        fp2 = contacts_db.message_fingerprint("bob", "hello", "2026-02-10T22:15:00")
        assert fp1 != fp2

    def test_empty_timestamp(self):
        fp = contacts_db.message_fingerprint("alice", "hello", "")
        assert isinstance(fp, str) and len(fp) == 16

    def test_strips_whitespace(self):
        fp1 = contacts_db.message_fingerprint("a", "  hello  ", "2026-01-01T00:00")
        fp2 = contacts_db.message_fingerprint("a", "hello", "2026-01-01T00:00")
        assert fp1 == fp2


class TestAddContact:
    def test_add_new(self, isolated_db):
        result = contacts_db.add_contact("alice", display_name="Alice")
        assert result["ig_username"] == "alice"
        assert result["display_name"] == "Alice"
        assert result["relationship_stage"] == "new"

    def test_add_duplicate_returns_existing(self, isolated_db):
        contacts_db.add_contact("alice")
        result = contacts_db.add_contact("alice")
        assert result["ig_username"] == "alice"  # 返回已有记录


class TestAddMessage:
    def test_add_and_retrieve(self, isolated_db):
        contacts_db.add_contact("alice")
        msg = contacts_db.add_message("alice", "alice", "hello")
        assert msg is not None
        assert msg["content"] == "hello"
        assert msg["fingerprint"]

    def test_dedup_same_fingerprint(self, isolated_db):
        contacts_db.add_contact("alice")
        ts = "2026-02-10T22:15:30"
        msg1 = contacts_db.add_message("alice", "alice", "hello", timestamp=ts)
        msg2 = contacts_db.add_message("alice", "alice", "hello", timestamp=ts)
        assert msg1 is not None
        assert msg2 is None  # 已去重

    def test_auto_creates_contact(self, isolated_db):
        msg = contacts_db.add_message("newuser", "newuser", "hi")
        assert msg is not None
        assert contacts_db.contact_exists("newuser")

    def test_max_messages_trim(self, isolated_db):
        contacts_db.add_contact("alice")
        for i in range(510):
            contacts_db.add_message(
                "alice", "alice", f"msg-{i}",
                timestamp=f"2026-01-01T{i // 60:02d}:{i % 60:02d}:00"
            )
        msgs = contacts_db.get_messages("alice", limit=600)
        assert len(msgs) <= 500


class TestGetDueContacts:
    def test_none_interest_skipped(self, isolated_db):
        contacts_db.add_contact("alice")
        contacts_db.update_contact("alice", interest_level="none")
        due = contacts_db.get_due_contacts()
        assert len(due) == 0

    def test_never_contacted_is_due(self, isolated_db):
        contacts_db.add_contact("alice")
        contacts_db.update_contact("alice", interest_level="interested")
        due = contacts_db.get_due_contacts()
        assert len(due) == 1

    def test_recently_reminded_skipped(self, isolated_db):
        contacts_db.add_contact("alice")
        contacts_db.update_contact(
            "alice",
            interest_level="interested",
            last_reminded_at=datetime.now().isoformat(),
        )
        due = contacts_db.get_due_contacts()
        assert len(due) == 0
```

### 10.2 ig_monitor 单元测试

```python
# tests/unit/test_ig_monitor.py

import json
import pytest
from unittest.mock import AsyncMock, patch

import ig_monitor


class TestDetectNewMessages:
    @pytest.fixture
    def last_state(self):
        return {
            "conversations": {
                "Alice": {
                    "display_name": "Alice",
                    "last_message": "old message",
                    "snippet_sender": "them",
                },
            }
        }

    async def test_new_conversation_from_them(self, last_state):
        current = [
            {"display_name": "Bob", "last_message": "hey", "snippet_sender": "them", "thread_url": "Bob"}
        ]
        result = await ig_monitor.detect_new_messages(current, last_state)
        assert len(result) == 1
        assert result[0]["type"] == "new_conversation"
        assert result[0]["display_name"] == "Bob"

    async def test_new_conversation_from_me_ignored(self, last_state):
        current = [
            {"display_name": "Bob", "last_message": "hey", "snippet_sender": "me", "thread_url": "Bob"}
        ]
        result = await ig_monitor.detect_new_messages(current, last_state)
        assert len(result) == 0

    async def test_changed_message_from_them(self, last_state):
        current = [
            {"display_name": "Alice", "last_message": "new message!", "snippet_sender": "them", "thread_url": "Alice"}
        ]
        result = await ig_monitor.detect_new_messages(current, last_state)
        assert len(result) == 1
        assert result[0]["type"] == "new_message"

    async def test_changed_message_from_me_ignored(self, last_state):
        current = [
            {"display_name": "Alice", "last_message": "my reply", "snippet_sender": "me", "thread_url": "Alice"}
        ]
        result = await ig_monitor.detect_new_messages(current, last_state)
        assert len(result) == 0

    async def test_no_changes(self, last_state):
        current = [
            {"display_name": "Alice", "last_message": "old message", "snippet_sender": "them", "thread_url": "Alice"}
        ]
        result = await ig_monitor.detect_new_messages(current, last_state)
        assert len(result) == 0
```

### 10.3 ai_suggest 单元测试

```python
# tests/unit/test_ai_suggest.py

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

import ai_suggest


class TestGetSuggestions:
    async def test_no_api_key_returns_empty(self, monkeypatch):
        from config import CONFIG
        monkeypatch.setitem(CONFIG, "openai_api_key", "")
        result = await ai_suggest.get_suggestions("alice", "hello")
        assert result == []

    async def test_normal_response(self, mock_openai, monkeypatch):
        from config import CONFIG
        monkeypatch.setitem(CONFIG, "openai_api_key", "test-key")
        result = await ai_suggest.get_suggestions("alice", "hello")
        assert len(result) == 3

    async def test_timeout_returns_empty(self, monkeypatch):
        import asyncio
        from config import CONFIG
        monkeypatch.setitem(CONFIG, "openai_api_key", "test-key")

        async def slow_create(**kwargs):
            await asyncio.sleep(20)

        mock_client = AsyncMock()
        mock_client.chat.completions.create = slow_create
        monkeypatch.setattr("ai_suggest.AsyncOpenAI", lambda **kw: mock_client)

        result = await ai_suggest.get_suggestions("alice", "hello")
        assert result == []

    async def test_markdown_wrapped_response(self, monkeypatch):
        from config import CONFIG
        monkeypatch.setitem(CONFIG, "openai_api_key", "test-key")

        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = '```json\n["a", "b", "c"]\n```'

        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(return_value=mock_response)
        monkeypatch.setattr("ai_suggest.AsyncOpenAI", lambda **kw: mock_client)

        result = await ai_suggest.get_suggestions("alice", "hello")
        assert result == ["a", "b", "c"]


class TestParseJsonList:
    def test_valid_json(self):
        assert ai_suggest._parse_json_list('["a", "b"]') == ["a", "b"]

    def test_markdown_wrapped(self):
        text = '```json\n["x", "y"]\n```'
        assert ai_suggest._parse_json_list(text) == ["x", "y"]

    def test_invalid_json(self):
        assert ai_suggest._parse_json_list("not json") == []

    def test_max_items(self):
        result = ai_suggest._parse_json_list('["a","b","c","d","e"]', max_items=3)
        assert len(result) == 3

    def test_truncates_long_items(self):
        long_text = "x" * 200
        result = ai_suggest._parse_json_list(f'["{long_text}"]')
        assert len(result[0]) == 150


class TestAnalyzeRelationship:
    async def test_no_api_key(self, monkeypatch):
        from config import CONFIG
        monkeypatch.setitem(CONFIG, "openai_api_key", "")
        result = await ai_suggest.analyze_relationship("alice", [{"sender": "them", "content": "hi"}])
        assert result == {"interest_level": "none", "relationship_stage": "new"}

    async def test_no_history(self, monkeypatch):
        from config import CONFIG
        monkeypatch.setitem(CONFIG, "openai_api_key", "test-key")
        result = await ai_suggest.analyze_relationship("alice", [])
        assert result == {"interest_level": "none", "relationship_stage": "new"}
```

### 10.4 relationship 单元测试

```python
# tests/unit/test_relationship.py

import pytest
from datetime import datetime, timedelta
from unittest.mock import patch
from freezegun import freeze_time

import relationship


class TestGetStageInfo:
    def test_valid_stages(self):
        for stage in ("new", "flirting", "dating"):
            info = relationship.get_stage_info(stage)
            assert "label" in info
            assert "interval_h" in info
            assert "emoji" in info

    def test_invalid_stage_returns_new(self):
        info = relationship.get_stage_info("nonexistent")
        assert info == relationship.STAGES["new"]


class TestGetTimeContext:
    @freeze_time("2026-02-09 09:00:00")  # 周一
    def test_weekday_morning(self):
        assert relationship.get_time_context() == "工作日 早上"

    @freeze_time("2026-02-14 20:00:00")  # 周六
    def test_weekend_evening(self):
        assert relationship.get_time_context() == "周末 晚上"

    @freeze_time("2026-02-13 19:00:00")  # 周五
    def test_friday_evening(self):
        result = relationship.get_time_context()
        assert "周五晚上" in result

    @freeze_time("2026-02-09 01:00:00")  # 周一深夜
    def test_late_night(self):
        result = relationship.get_time_context()
        assert "深夜" in result


class TestFormatLastChatAgo:
    def test_no_last_chat(self):
        assert relationship.format_last_chat_ago({}) == "从未聊过"

    def test_recent(self):
        contact = {"last_chat_at": (datetime.now() - timedelta(minutes=10)).isoformat()}
        assert relationship.format_last_chat_ago(contact) == "刚刚"

    def test_hours_ago(self):
        contact = {"last_chat_at": (datetime.now() - timedelta(hours=5)).isoformat()}
        assert relationship.format_last_chat_ago(contact) == "5小时前"

    def test_days_ago(self):
        contact = {"last_chat_at": (datetime.now() - timedelta(days=3)).isoformat()}
        assert relationship.format_last_chat_ago(contact) == "3天前"

    def test_invalid_timestamp(self):
        contact = {"last_chat_at": "not-a-date"}
        assert relationship.format_last_chat_ago(contact) == "未知"
```

---

## 11. 异步测试模式

### 模式 1：简单异步函数测试

```python
# pytest-asyncio 的 asyncio_mode="auto" 自动处理此类测试
async def test_detect_new_messages():
    result = await ig_monitor.detect_new_messages([], {"conversations": {}})
    assert result == []
```

### 模式 2：Mock 异步依赖

```python
async def test_scrape_inbox_returns_conversations(mock_ws):
    mock_ws.on_js("results", json.dumps([
        {"display_name": "Alice", "last_message": "hi", "snippet_sender": "them"}
    ]))

    with patch("ig_monitor.cdp_core") as mock_cdp:
        mock_cdp.js = AsyncMock(return_value=json.dumps([
            {"display_name": "Alice", "last_message": "hi", "snippet_sender": "them"}
        ]))
        result = await ig_monitor.scrape_inbox(mock_ws)
        assert len(result) == 1
```

### 模式 3：使用 freezegun 测试时间相关逻辑

```python
from freezegun import freeze_time

@freeze_time("2026-02-10 15:00:00")
def test_due_contact_elapsed(isolated_db):
    contacts_db.add_contact("alice")
    contacts_db.update_contact(
        "alice",
        interest_level="interested",
        proactive_interval_hours=24,
    )
    # 手动将 last_proactive_at 设置为 25 小时前
    db = contacts_db._load()
    db["contacts"]["alice"]["last_proactive_at"] = "2026-02-09T14:00:00"
    contacts_db._save(db)

    due = contacts_db.get_due_contacts()
    assert any(c["ig_username"] == "alice" for c in due)
```

### 模式 4：测试 asyncio.Queue 交互

```python
async def test_reply_queue_consumed():
    import tg_bot
    await tg_bot.reply_queue.put({"contact": "alice", "message": "hi"})
    item = await asyncio.wait_for(tg_bot.reply_queue.get(), timeout=1)
    assert item["contact"] == "alice"
```

---

## 12. 实施路线图

### 第一阶段：基础建设（第 1 周）
- 搭建测试基础设施：`conftest.py`、`pyproject.toml`、fixtures
- 编写 `contacts_db` 单元测试（最高覆盖率，纯逻辑）
- 编写 `relationship` 单元测试
- 编写 `ai_suggest` 单元测试（Mock 密集型）
- 目标：40% 总体覆盖率

### 第二阶段：核心逻辑（第 2 周）
- 编写 `ig_monitor` 单元测试（检测逻辑）
- 编写 `tg_bot` 单元测试（处理器、回调、状态机）
- 编写 `cdp_core` 单元测试（Mock WebSocket）
- 目标：65% 总体覆盖率

### 第三阶段：集成（第 3 周）
- 编写关键流程的集成测试
- 编写 `ig_deep_sync` 单元测试
- 编写 `ig_sender` 单元测试
- 编写 `orchestrator` 测试
- 目标：75% 总体覆盖率

### 第四阶段：CI/CD（第 4 周）
- 搭建 GitHub Actions
- 添加覆盖率报告
- 添加质量门禁
- 编写端到端冒烟测试

---

## 附录 A：运行测试

```bash
# 运行所有单元测试
pytest tests/unit/ -v

# 运行并生成覆盖率报告
pytest tests/unit/ --cov=. --cov-report=term-missing

# 运行特定测试文件
pytest tests/unit/test_contacts_db.py -v

# 仅运行 P0 关键测试（按命名约定）
pytest tests/unit/ -k "dedup or detect_new or auth_check or no_api_key"

# 运行集成测试
pytest tests/integration/ -v -m integration

# 运行除慢速/端到端之外的所有测试
pytest tests/ -m "not slow and not e2e"

# 生成 HTML 覆盖率报告
pytest tests/ --cov=. --cov-report=html
open htmlcov/index.html
```

## 附录 B：关键决策

1. **CI 中不使用真实 Chrome** -- 所有 CDP 交互通过 `MockCDPWebSocket` Mock。这样保持测试快速且 CI 简单。

2. **不进行真实 API 调用** -- OpenAI 和 Telegram API 均被 Mock。测试验证提示词构建和响应解析，而非 API 连通性。

3. **通过 tmp_path 实现文件隔离** -- 每个涉及 `contacts.json`、`last_state.json` 或 `sync_state.json` 的测试都使用临时目录。不会污染真实数据。

4. **asyncio_mode="auto"** -- 所有 `async def test_*` 函数由 pytest-asyncio 自动处理。无需 `@pytest.mark.asyncio` 装饰器。

5. **使用 freezegun 处理时间** -- `get_due_contacts`、`format_last_chat_ago`、`get_time_context` 和间隔计算都依赖 `datetime.now()`。freezegun 使其确定性。

6. **使用工厂函数而非原始字典** -- `make_contact()`、`make_message()`、`make_conversation()` 确保测试数据始终匹配当前模式，即使字段在演进。
