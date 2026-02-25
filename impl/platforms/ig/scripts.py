"""impl/platforms/ig/scripts.py -- IG 平台共享 JS 脚本常量。

monitor 和 syncer 共用这些 JS 片段，避免重复。
"""

# 收件箱抓取 JS
SCRAPE_INBOX_JS = """
(function() {
    let results = [];
    let buttons = document.querySelectorAll('div[role="button"]');
    let timeRegex = /^(\\d+\\s*(天|周|小时|分钟|秒|[dhmsw]|ชั่วโมง|นาที|วัน|สัปดาห์)|在线|刚刚|昨天|Active|Just now|Yesterday|เมื่อวาน|\\d+\\s*分钟前在线)/;
    let mePrefix = /^(你[：:]\\s*|You:\\s*|คุณ:\\s*|You sent |你发送了)/;

    for (let btn of buttons) {
        if (!btn.querySelector('img')) continue;
        let text = btn.innerText.trim();
        let isConversation = text.includes('·') || /\\d+\\s*分钟前在线/.test(text);
        if (!isConversation) continue;

        let lines = text.split('\\n').map(l => l.trim()).filter(l => l.length > 0 && l !== '·' && l !== '\\u00a0');
        if (lines.length < 1) continue;

        let data = {};
        data.display_name = lines[0];

        for (let i = lines.length - 1; i >= 1; i--) {
            if (timeRegex.test(lines[i])) {
                data.relative_time = lines[i];
                lines.splice(i, 1);
                break;
            }
        }

        if (lines.length > 1) {
            let msg = lines[1];
            if (mePrefix.test(msg)) {
                data.snippet_sender = 'me';
                data.last_message = msg.replace(mePrefix, '').trim();
            } else {
                data.snippet_sender = 'them';
                data.last_message = msg;
            }
        } else {
            data.snippet_sender = '';
            data.last_message = '';
        }

        data.thread_url = data.display_name;
        data.thread_id = '';
        var parent = btn;
        for (var p = 0; p < 15; p++) {
            if (!parent) break;
            var link = parent.querySelector('a[href*="/direct/t/"]');
            if (link) {
                var m = link.href.match(/\\/direct\\/t\\/(\\d+)\\//);
                if (m) { data.thread_id = m[1]; break; }
            }
            parent = parent.parentElement;
        }

        if (data.display_name) results.push(data);
    }
    return JSON.stringify(results);
})()
"""

# 收件箱侧边栏滚动 JS
SCROLL_INBOX_JS = """
(function() {
    var allDivs = document.querySelectorAll('div');
    var container = null;
    for (var i = 0; i < allDivs.length; i++) {
        var d = allDivs[i];
        var style = window.getComputedStyle(d);
        if ((style.overflowY === 'auto' || style.overflowY === 'scroll') && d.scrollHeight > 100) {
            var rect = d.getBoundingClientRect();
            if (rect.left < 400 && rect.width > 50 && rect.width < 500) {
                container = d;
                break;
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

# 对话详情页消息抓取 JS
THREAD_SCRAPE_JS = r"""
(function() {
    var messages = [];

    var allDivs = document.querySelectorAll('div');
    var container = null;
    for (var i = 0; i < allDivs.length; i++) {
        var d = allDivs[i];
        var style = window.getComputedStyle(d);
        if ((style.overflowY === 'auto' || style.overflowY === 'scroll') && d.scrollHeight > 100) {
            var rect = d.getBoundingClientRect();
            if (rect.left >= 400) {
                container = d;
                break;
            }
        }
    }
    if (!container) return JSON.stringify([]);

    var wrapper = container.children[0];
    if (!wrapper) return JSON.stringify([]);

    var msgArea = null;
    var maxChildren = 0;
    for (var i = 0; i < wrapper.children.length; i++) {
        var ch = wrapper.children[i];
        if (ch.children.length > maxChildren) {
            maxChildren = ch.children.length;
            msgArea = ch;
        }
    }
    if (!msgArea || maxChildren <= 1) {
        msgArea = wrapper;
    }

    var containerRect = container.getBoundingClientRect();
    var containerMidX = containerRect.left + containerRect.width / 2;
    var currentTime = '';
    var dateRegex = /^(\d{4}年\d+月\d+日|\d{4}\/\d+\/\d+|今天|昨天|Yesterday|Today|周[一二三四五六日]|星期|เมื่อวาน|วัน)/;
    var skipTexts = ['查看个人主页', 'Instagram', '已读', '发消息'];

    for (var i = 0; i < msgArea.children.length; i++) {
        var block = msgArea.children[i];
        var blockText = block.textContent.trim();
        if (!blockText) continue;

        var blockRect = block.getBoundingClientRect();
        if (blockRect.height < 2) continue;

        var isSkip = false;
        for (var s = 0; s < skipTexts.length; s++) {
            if (blockText === skipTexts[s]) { isSkip = true; break; }
        }
        if (isSkip) continue;
        if (blockText.includes('Instagram') && blockText.includes('查看个人主页')) continue;

        var innerSpans = block.querySelectorAll('span, div');
        var dateText = '';
        for (var j = 0; j < Math.min(8, innerSpans.length); j++) {
            var t = innerSpans[j].textContent.trim();
            if (t && dateRegex.test(t) && t.length < 30
                && innerSpans[j].children.length === 0) {
                dateText = t;
                break;
            }
        }
        if (dateText) currentTime = dateText;

        var msgContent = '';
        var hasMedia = false;

        var dirAuto = block.querySelector('div[dir="auto"]');
        if (dirAuto) {
            msgContent = dirAuto.textContent.trim();
        }

        if (!msgContent) {
            var leafSpans = block.querySelectorAll('span');
            var parts = [];
            for (var k = 0; k < leafSpans.length; k++) {
                var sp = leafSpans[k];
                if (sp.children.length > 0) continue;
                if (sp.closest('button')) continue;
                var spText = sp.textContent.trim();
                if (spText && spText !== dateText && !dateRegex.test(spText)) {
                    parts.push(spText);
                }
            }
            if (parts.length > 0) {
                msgContent = parts.join(' ');
            }
        }

        if (!msgContent) {
            if (block.querySelector('video')) {
                msgContent = '[视频]'; hasMedia = true;
            } else if (block.querySelector('audio')) {
                msgContent = '[语音]'; hasMedia = true;
            } else if (block.querySelector('img[src*="cdninstagram"], img[src*="scontent"]')) {
                msgContent = '[图片]'; hasMedia = true;
            }
        }

        if (!msgContent) continue;
        if (dateRegex.test(msgContent) && msgContent.length < 30) continue;
        if (msgContent === '已读' || msgContent.indexOf('无法加载消息') === 0) continue;

        var sender = 'me';
        var avatar = block.querySelector('img[draggable="false"][alt]');
        if (avatar) {
            sender = 'them';
        } else {
            var bubble = dirAuto || block;
            var bubbleRect = bubble.getBoundingClientRect();
            var bubbleCenterX = bubbleRect.left + bubbleRect.width / 2;
            if (bubbleCenterX < containerMidX) {
                sender = 'them';
            }
        }

        messages.push({
            position: i,
            type: hasMedia ? 'media' : 'text',
            content: msgContent.substring(0, 500),
            sender: sender,
            time_raw: currentTime
        });
    }
    return JSON.stringify(messages);
})()
"""

# 点击对话的 JS 函数声明（用 js_with_args 安全传参）
CLICK_CONVERSATION_JS = """
(function(targetName) {
    var spans = document.querySelectorAll('span');
    for (var i = 0; i < spans.length; i++) {
        if (spans[i].textContent.trim() === targetName) {
            var el = spans[i].closest('[role="button"], [role="listitem"], [tabindex], a');
            if (el) { el.click(); return 'clicked'; }
        }
    }
    return 'not_found';
})
"""

# 收件箱侧边栏滚动回顶部 JS
SCROLL_INBOX_TOP_JS = """
(function() {
    var allDivs = document.querySelectorAll('div');
    for (var i = 0; i < allDivs.length; i++) {
        var d = allDivs[i];
        var style = window.getComputedStyle(d);
        if ((style.overflowY === 'auto' || style.overflowY === 'scroll') && d.scrollHeight > 100) {
            var rect = d.getBoundingClientRect();
            if (rect.left < 400 && rect.width > 50 && rect.width < 500) {
                d.scrollTop = 0;
                return 'scrolled_top';
            }
        }
    }
    return 'no_container';
})()
"""

# 对话详情页向上滚动 JS
SCROLL_UP_JS = """
(function() {
    var allDivs = document.querySelectorAll('div');
    var container = null;
    for (var i = 0; i < allDivs.length; i++) {
        var d = allDivs[i];
        var style = window.getComputedStyle(d);
        if ((style.overflowY === 'auto' || style.overflowY === 'scroll') && d.scrollHeight > 100) {
            var rect = d.getBoundingClientRect();
            if (rect.left >= 400) { container = d; break; }
        }
    }
    if (!container) return 'no_container';

    var oldScrollTop = container.scrollTop;
    var minScroll = -(container.scrollHeight - container.clientHeight);
    container.scrollBy(0, -500);
    if (container.scrollTop < minScroll) container.scrollTop = minScroll;
    return container.scrollTop < oldScrollTop ? 'scrolled' : 'at_top';
})()
"""

# IG 发送：查找并点击联系人 JS
FIND_CONTACT_JS = """function(targetName) {
    // 精确匹配
    for (const span of document.querySelectorAll('span')) {
        const text = span.textContent.trim();
        if (text === targetName) {
            const el = span.closest('a, [role="button"], [role="listitem"], [tabindex]');
            if (el) { el.click(); return JSON.stringify({success: true, matched: text}); }
            let p = span;
            for (let i = 0; i < 15; i++) {
                p = p.parentElement;
                if (!p) break;
                if (p.tagName === 'A' || p.getAttribute('role') === 'button' || p.tabIndex >= 0) {
                    p.click(); return JSON.stringify({success: true, matched: text});
                }
            }
        }
    }
    // 模糊匹配
    for (const span of document.querySelectorAll('span')) {
        const text = span.textContent.trim();
        if ((text.includes(targetName) || targetName.includes(text)) && text.length > 1) {
            const el = span.closest('a, [role="button"], [role="listitem"], [tabindex]');
            if (el) { el.click(); return JSON.stringify({success: true, matched: text, partial: true}); }
        }
    }
    // 收集可用名称
    let names = [];
    for (const item of document.querySelectorAll('[role="listitem"], [role="option"]')) {
        const n = item.querySelector('span')?.textContent?.trim();
        if (n && n.length > 0 && n.length < 50) names.push(n);
    }
    return JSON.stringify({success: false, available: names.slice(0, 15)});
}"""

# 聚焦输入框 JS
FOCUS_INPUT_JS = """
(function() {
    let input = document.querySelector('[role="textbox"][contenteditable="true"]');
    if (input) { input.focus(); return 'textbox'; }
    input = document.querySelector('textarea[placeholder]');
    if (input) { input.focus(); return 'textarea'; }
    input = document.querySelector('[contenteditable="true"]');
    if (input) { input.focus(); return 'contenteditable'; }
    return '';
})()
"""

# 点击"发消息"按钮 JS（profile fallback）
CLICK_MESSAGE_BUTTON_JS = '(function(){var bs=document.querySelectorAll("button,[role=\\"button\\"]");for(var i=0;i<bs.length;i++){var t=bs[i].textContent.trim();if(t==="\u53d1\u6d88\u606f"||t==="Message"){bs[i].click();return "clicked"}}return "not_found"})()'
