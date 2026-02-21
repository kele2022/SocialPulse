"""impl/platforms/tiktok/scripts.py -- TikTok 平台共享 JS 脚本常量。

monitor / sender / syncer 共用这些 JS 片段。
TikTok 使用 data-e2e 属性作为稳定选择器。
"""

# ── 1. 收件箱抓取 JS（monitor 用） ──
SCRAPE_INBOX_JS = r"""
(async function() {
    // 轮询等待 chat-list-item 出现，最多 8 秒（16 × 500ms）
    var items = [];
    for (var attempt = 0; attempt < 16; attempt++) {
        items = document.querySelectorAll('[data-e2e="chat-list-item"]');
        if (items.length > 0) break;
        await new Promise(function(r) { setTimeout(r, 500); });
    }
    if (items.length === 0) return JSON.stringify([]);

    var results = [];
    var mePrefix = /^(You:|你[：:]\s*|You sent )/;

    for (var i = 0; i < items.length; i++) {
        var item = items[i];
        var text = item.innerText.trim();
        if (!text || text.length < 2) continue;

        var lines = text.split('\n').map(function(l) { return l.trim(); })
                        .filter(function(l) { return l.length > 0; });
        if (lines.length < 1) continue;

        var data = {};

        // display_name: 优先从 data-e2e="chat-uniqueid" 取
        var uidEl = item.querySelector('[data-e2e="chat-uniqueid"]');
        if (uidEl) {
            data.display_name = uidEl.textContent.trim();
        }
        // 昵称：从 InfoNickname 类名取
        var nickEl = item.querySelector('p[class*="InfoNickname"]');
        if (nickEl) {
            var nick = nickEl.textContent.trim();
            if (!data.display_name) data.display_name = nick;
        }
        // 兜底：取第一行文本
        if (!data.display_name) {
            data.display_name = lines[0];
        }

        // relative_time: TikTok 使用绝对日期（2026/2/6）或相对时间
        var timeRegex = /^(\d{4}\/\d{1,2}\/\d{1,2}|\d+\s*(天|周|小时|分钟|秒|[dhmsw]|hr|min|ago|Yesterday|Just now|刚刚|昨天))/i;
        for (var j = lines.length - 1; j >= 1; j--) {
            if (timeRegex.test(lines[j])) {
                data.relative_time = lines[j];
                lines.splice(j, 1);
                break;
            }
        }

        // last_message + snippet_sender
        // 跳过 display_name 行后取下一段文本
        var msgLine = '';
        for (var k = 1; k < lines.length; k++) {
            if (lines[k] !== data.display_name && lines[k] !== data.relative_time) {
                msgLine = lines[k];
                break;
            }
        }
        if (msgLine) {
            if (mePrefix.test(msgLine)) {
                data.snippet_sender = 'me';
                data.last_message = msgLine.replace(mePrefix, '').trim();
            } else {
                data.snippet_sender = 'them';
                data.last_message = msgLine;
            }
        } else {
            data.snippet_sender = '';
            data.last_message = '';
        }

        data.thread_url = data.display_name;
        data.thread_id = '';

        if (data.display_name) results.push(data);
    }

    return JSON.stringify(results);
})()
"""

# ── 2. 收件箱滚动 JS（monitor 用） ──
SCROLL_INBOX_JS = """
(function() {
    // TikTok messages 页面：左侧对话列表的可滚动容器
    var items = document.querySelectorAll('[data-e2e="chat-list-item"]');
    if (items.length === 0) return 'no_container';

    // 向上查找可滚动的祖先
    var el = items[0];
    var container = null;
    for (var i = 0; i < 20; i++) {
        el = el.parentElement;
        if (!el) break;
        var style = window.getComputedStyle(el);
        if ((style.overflowY === 'auto' || style.overflowY === 'scroll')
            && el.scrollHeight > el.clientHeight + 10) {
            container = el;
            break;
        }
    }
    if (!container) {
        // 备用：找左侧可滚动 div
        var allDivs = document.querySelectorAll('div');
        for (var i = 0; i < allDivs.length; i++) {
            var d = allDivs[i];
            var s = window.getComputedStyle(d);
            if ((s.overflowY === 'auto' || s.overflowY === 'scroll') && d.scrollHeight > 100) {
                var rect = d.getBoundingClientRect();
                if (rect.left < 400 && rect.width > 50 && rect.width < 500) {
                    container = d;
                    break;
                }
            }
        }
    }
    if (!container) return 'no_container';

    var oldScrollTop = container.scrollTop;
    var maxScroll = container.scrollHeight - container.clientHeight;
    container.scrollTop = Math.min(maxScroll, container.scrollTop + 600);
    return container.scrollTop > oldScrollTop ? 'scrolled' : 'at_bottom';
})()
"""

# ── 3. 查找并点击联系人 JS（sender 用） ──
# Runtime.callFunctionOn 格式，接收 targetName 参数
FIND_CONTACT_JS = """function(targetName) {
    var items = document.querySelectorAll('[data-e2e="chat-list-item"]');

    // 精确匹配
    for (var i = 0; i < items.length; i++) {
        var uidEl = items[i].querySelector('[data-e2e="chat-uniqueid"]');
        var nickEl = items[i].querySelector('p[class*="InfoNickname"]');
        var name = '';
        if (uidEl) name = uidEl.textContent.trim();
        if (!name && nickEl) name = nickEl.textContent.trim();
        if (!name) {
            var firstLine = items[i].innerText.trim().split('\\n')[0];
            name = firstLine ? firstLine.trim() : '';
        }
        if (name === targetName) {
            items[i].click();
            return JSON.stringify({success: true, matched: name});
        }
    }

    // 模糊匹配
    for (var i = 0; i < items.length; i++) {
        var uidEl = items[i].querySelector('[data-e2e="chat-uniqueid"]');
        var nickEl = items[i].querySelector('p[class*="InfoNickname"]');
        var name = '';
        if (uidEl) name = uidEl.textContent.trim();
        if (!name && nickEl) name = nickEl.textContent.trim();
        if (!name) {
            var firstLine = items[i].innerText.trim().split('\\n')[0];
            name = firstLine ? firstLine.trim() : '';
        }
        if (name && (name.includes(targetName) || targetName.includes(name)) && name.length > 1) {
            items[i].click();
            return JSON.stringify({success: true, matched: name, partial: true});
        }
    }

    // 收集可用名称
    var names = [];
    for (var i = 0; i < items.length; i++) {
        var uidEl = items[i].querySelector('[data-e2e="chat-uniqueid"]');
        var nickEl = items[i].querySelector('p[class*="InfoNickname"]');
        var n = '';
        if (uidEl) n = uidEl.textContent.trim();
        if (!n && nickEl) n = nickEl.textContent.trim();
        if (n && n.length > 0 && n.length < 50) names.push(n);
    }
    return JSON.stringify({success: false, available: names.slice(0, 15)});
}"""

# ── 4. 聚焦输入框 JS（sender 用） ──
FOCUS_INPUT_JS = """
(function() {
    // TikTok DM 输入框是 contenteditable div
    var input = document.querySelector('div[role="textbox"][aria-label*="Send a message"]');
    if (input) { input.focus(); return 'textbox_aria'; }
    input = document.querySelector('div[role="textbox"][contenteditable="true"]');
    if (input) { input.focus(); return 'textbox'; }
    input = document.querySelector('div[contenteditable="true"]');
    if (input) { input.focus(); return 'contenteditable'; }
    return '';
})()
"""

# ── 5. 点击"Send message"按钮 JS（sender 备用路径，用户主页） ──
CLICK_MESSAGE_BUTTON_JS = """
(async function() {
    // 直接找 Send message 按钮（优先，无需菜单）
    var buttons = document.querySelectorAll('button, [role="button"], a');
    for (var i = 0; i < buttons.length; i++) {
        var t = buttons[i].textContent.trim();
        if (t === 'Send message' || t === '发消息' || t === 'Message') {
            buttons[i].click();
            return 'clicked';
        }
    }
    // 用户主页：找三点菜单
    var moreBtn = document.querySelector('[data-e2e="user-more"]');
    if (moreBtn) {
        moreBtn.click();
        // 等待菜单展开
        await new Promise(function(r) { setTimeout(r, 800); });
        var items = document.querySelectorAll('[role="menuitem"], [role="option"], button, a');
        for (var i = 0; i < items.length; i++) {
            var t = items[i].textContent.trim();
            if (t === 'Send message' || t === '发消息' || t === '发送消息') {
                items[i].click();
                return 'clicked';
            }
        }
    }
    return 'not_found';
})()
"""

# ── 6. 对话详情页消息抓取 JS（syncer 用） ──
THREAD_SCRAPE_JS = r"""
(function() {
    var messages = [];
    var chatItems = document.querySelectorAll('[data-e2e="chat-item"]');

    if (chatItems.length === 0) {
        // 备用：右侧消息区域的子元素
        var allDivs = document.querySelectorAll('div');
        var container = null;
        for (var i = 0; i < allDivs.length; i++) {
            var d = allDivs[i];
            var style = window.getComputedStyle(d);
            if ((style.overflowY === 'auto' || style.overflowY === 'scroll') && d.scrollHeight > 100) {
                var rect = d.getBoundingClientRect();
                if (rect.left >= 300 && rect.width > 300) {
                    container = d;
                    break;
                }
            }
        }
        if (!container) return JSON.stringify([]);

        // 遍历容器中的消息块
        var children = container.querySelectorAll('div[class]');
        for (var i = 0; i < children.length; i++) {
            var block = children[i];
            var text = block.textContent.trim();
            if (!text || text.length < 1) continue;
            var rect = block.getBoundingClientRect();
            if (rect.height < 10 || rect.width < 50) continue;

            var containerRect = container.getBoundingClientRect();
            var midX = containerRect.left + containerRect.width / 2;
            var blockMidX = rect.left + rect.width / 2;

            // TikTok: 右侧=对方，左侧=我
            messages.push({
                position: i,
                type: 'text',
                content: text.substring(0, 500),
                sender: blockMidX > midX ? 'them' : 'me',
                time_raw: ''
            });
        }
        return JSON.stringify(messages);
    }

    // 使用 data-e2e="chat-item" 提取
    var containerRect = null;
    var parent = chatItems[0];
    for (var p = 0; p < 20; p++) {
        parent = parent.parentElement;
        if (!parent) break;
        var style = window.getComputedStyle(parent);
        if ((style.overflowY === 'auto' || style.overflowY === 'scroll') && parent.scrollHeight > 100) {
            containerRect = parent.getBoundingClientRect();
            break;
        }
    }
    if (!containerRect) {
        containerRect = document.body.getBoundingClientRect();
    }
    var midX = containerRect.left + containerRect.width / 2;

    // 收集时间戳分隔符（TikTok 在消息之间插入时间）
    var timeRegex = /^(\d{4}[\/-]\d{1,2}[\/-]\d{1,2}(\s+\d{1,2}:\d{2})?|Yesterday|Today|刚刚|昨天|今天|\d+:\d{2}\s*(AM|PM)?)/i;
    var lastTimeRaw = '';

    for (var i = 0; i < chatItems.length; i++) {
        var item = chatItems[i];
        var content = '';

        // 检查是否为时间分隔符
        var rawText = item.textContent.trim();
        if (rawText && timeRegex.test(rawText) && rawText.length < 40) {
            lastTimeRaw = rawText;
            continue;
        }

        // 尝试获取文本内容
        var textEl = item.querySelector('div[dir="auto"], span[dir="auto"], p');
        if (textEl) {
            content = textEl.textContent.trim();
        }
        if (!content) {
            content = rawText;
        }

        // 检查媒体
        var hasMedia = false;
        if (!content) {
            if (item.querySelector('video')) {
                content = '[视频]'; hasMedia = true;
            } else if (item.querySelector('img[src*="tiktok"]')) {
                content = '[图片]'; hasMedia = true;
            } else if (item.querySelector('audio')) {
                content = '[语音]'; hasMedia = true;
            }
        }

        if (!content) continue;

        // 过滤系统消息
        var sysRegex = /^(你删除了|You deleted|You unsent|消息已撤回|This message was deleted|Encryption|加密)/;
        if (sysRegex.test(content)) continue;

        // sender 判断：TikTok 布局 — 右侧=对方（带头像），左侧=我
        var itemRect = item.getBoundingClientRect();
        var itemMidX = itemRect.left + itemRect.width / 2;
        var sender = itemMidX > midX ? 'them' : 'me';

        // 头像确认：有头像的是对方（TikTok 只在对方消息旁显示头像）
        var avatar = item.querySelector('img[alt]');
        if (avatar) {
            var avatarSrc = avatar.getAttribute('src') || '';
            // 排除表情/贴纸图片，只考虑头像
            if (avatarSrc.indexOf('avatar') >= 0 || avatarSrc.indexOf('musically') >= 0
                || avatar.width <= 48) {
                sender = 'them';
            }
        }

        messages.push({
            position: i,
            type: hasMedia ? 'media' : 'text',
            content: content.substring(0, 500),
            sender: sender,
            time_raw: lastTimeRaw
        });
    }

    return JSON.stringify(messages);
})()
"""

# ── 7. 对话详情页向上滚动 JS（syncer 用） ──
SCROLL_UP_JS = """
(function() {
    var container = null;

    // 优先：从 chat-item 向上查找可滚动祖先
    var chatItem = document.querySelector('[data-e2e="chat-item"]');
    if (chatItem) {
        var el = chatItem;
        for (var i = 0; i < 20; i++) {
            el = el.parentElement;
            if (!el) break;
            var style = window.getComputedStyle(el);
            if ((style.overflowY === 'auto' || style.overflowY === 'scroll')
                && el.scrollHeight > el.clientHeight + 10) {
                container = el;
                break;
            }
        }
    }

    // 备用：找右侧可滚动 div
    if (!container) {
        var allDivs = document.querySelectorAll('div');
        for (var i = 0; i < allDivs.length; i++) {
            var d = allDivs[i];
            var style = window.getComputedStyle(d);
            if ((style.overflowY === 'auto' || style.overflowY === 'scroll') && d.scrollHeight > 100) {
                var rect = d.getBoundingClientRect();
                if (rect.left >= 300 && rect.width > 300) {
                    container = d;
                    break;
                }
            }
        }
    }
    if (!container) return 'no_container';

    var oldScrollTop = container.scrollTop;
    container.scrollBy(0, -500);
    return container.scrollTop < oldScrollTop ? 'scrolled' : 'at_top';
})()
"""
