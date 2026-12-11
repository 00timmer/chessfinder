// AI 助手（所有 app 共用）。网页 → Cloudflare Worker（chess-ai /app）→ NVIDIA。
// NVIDIA 的钥匙只存在 Worker 里，这个文件里没有任何钥匙。
// 用法：页面里先设 window.AI_APP = { app, title, chips, context, bottom }，再引入本文件。
//   app     : Worker 里登记过的 app 名（daodejing、bible、jizhang ……）
//   chips   : [{ label, q }]，q 可以是字符串或返回字符串的函数
//   context : 返回当前页面内容（字符串）的函数，会一起发给 AI
//   bottom  : 按钮离底部的距离（像素），避开底部导航栏
//   top     : 改成放在顶部（离顶部的像素），避开底部的键盘或按钮
(function () {
  var URL_ = (window.AI_URL || 'https://chess-ai.pp-tracker-demo.workers.dev') + '/app';

  function ask(task, q, ctx, history) {
    var cfg = window.AI_APP || {};
    return fetch(URL_, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ app: cfg.app, task: task || 'chat', q: q, ctx: ctx || '', history: history || [] })
    }).then(function (r) {
      return r.json().then(function (d) {
        if (!r.ok || !d.a) {
          var msg = r.status === 429 ? '问得太快了，等几分钟再试。' : r.status === 403 ? '这个网址不能用 AI（只在正式网站上可用）。' : 'AI 暂时没有回答，请稍后再试。';
          throw new Error(msg);
        }
        return d.a;
      });
    });
  }

  // 从 AI 的回答里取出 JSON（容忍 ``` 包裹和前后多余文字）
  function parseJSON(a) {
    var s = String(a).replace(/```(?:json)?/g, '');
    var i = s.search(/[\[{]/), j = Math.max(s.lastIndexOf(']'), s.lastIndexOf('}'));
    if (i < 0 || j < i) throw new Error('AI 没有给出可用的结果，请换个说法再试。');
    return JSON.parse(s.slice(i, j + 1));
  }

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; });
  }
  function md(s) {
    return esc(s)
      .replace(/^#{1,4}\s*(.+)$/gm, '<b>$1</b>')
      .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
      .replace(/^\s*[-*•]\s+/gm, '• ')
      .replace(/\n/g, '<br>');
  }

  var css = '\
.aiw-btn{position:fixed;right:16px;z-index:99990;border:0;border-radius:999px;padding:12px 16px;font:600 15px/1 system-ui,-apple-system,sans-serif;color:#fff;background:linear-gradient(135deg,#6d5dfc,#b44bd8);box-shadow:0 4px 14px rgba(0,0,0,.25);cursor:pointer}\
.aiw-panel{position:fixed;right:12px;left:auto;z-index:99991;width:min(420px,calc(100vw - 24px));height:min(560px,calc(100vh - 120px));display:none;flex-direction:column;background:#fff;color:#222;border-radius:16px;box-shadow:0 10px 40px rgba(0,0,0,.3);font:15px/1.55 system-ui,-apple-system,sans-serif;overflow:hidden}\
.aiw-panel.open{display:flex}\
.aiw-head{display:flex;align-items:center;justify-content:space-between;padding:12px 14px;background:linear-gradient(135deg,#6d5dfc,#b44bd8);color:#fff;font-weight:600}\
.aiw-head button{background:none;border:0;color:#fff;font-size:22px;cursor:pointer;line-height:1}\
.aiw-log{flex:1;overflow:auto;padding:12px 14px}\
.aiw-msg{margin:0 0 10px;padding:9px 12px;border-radius:12px;max-width:92%;word-wrap:break-word}\
.aiw-q{margin-left:auto;background:#eef;color:#223}\
.aiw-a{background:#f5f5f7}\
.aiw-err{background:#fff0f0;color:#a33}\
.aiw-chips{display:flex;flex-wrap:wrap;gap:6px;padding:0 14px 8px}\
.aiw-chips button{border:1px solid #d6d0ff;background:#f7f5ff;color:#4b3fd1;border-radius:999px;padding:5px 10px;font-size:13px;cursor:pointer}\
.aiw-form{display:flex;gap:8px;padding:10px 12px;border-top:1px solid #eee}\
.aiw-form textarea{flex:1;resize:none;border:1px solid #ddd;border-radius:10px;padding:8px 10px;font:inherit;height:42px;color:#222;background:#fff}\
.aiw-form button{border:0;border-radius:10px;padding:0 14px;background:#6d5dfc;color:#fff;font-weight:600;cursor:pointer}\
.aiw-note{font-size:11px;color:#999;padding:0 14px 6px}\
@media (prefers-color-scheme:dark){.aiw-panel{background:#1e1e24;color:#eee}.aiw-a{background:#2a2a33}.aiw-q{background:#33335a;color:#eef}.aiw-form{border-color:#333}.aiw-form textarea{background:#2a2a33;color:#eee;border-color:#444}.aiw-chips button{background:#2a2840;border-color:#4b4380;color:#c9c2ff}}';

  function mount() {
    var cfg = window.AI_APP || {};
    if (!cfg.app || document.querySelector('.aiw-btn')) return;
    var bottom = cfg.bottom || 20;
    var st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
    var btn = document.createElement('button');
    btn.className = 'aiw-btn'; if (cfg.top) btn.style.top = cfg.top + 'px'; else btn.style.bottom = bottom + 'px'; btn.textContent = '✨ AI';
    var p = document.createElement('div');
    p.className = 'aiw-panel'; if (cfg.top) p.style.top = (cfg.top + 52) + 'px'; else p.style.bottom = (bottom + 56) + 'px';
    p.innerHTML = '<div class="aiw-head"><span></span><button aria-label="关闭">×</button></div>' +
      '<div class="aiw-log"></div><div class="aiw-chips"></div>' +
      '<div class="aiw-note">AI 的回答可能有错，请自己判断。</div>' +
      '<form class="aiw-form"><textarea placeholder=""></textarea><button>发送</button></form>';
    p.querySelector('.aiw-head span').textContent = cfg.title || 'AI 助手';
    var ta = p.querySelector('textarea'); ta.placeholder = cfg.placeholder || '问点什么…';
    var log = p.querySelector('.aiw-log'), chips = p.querySelector('.aiw-chips');
    var history = [], busy = false;

    function add(cls, html) { var d = document.createElement('div'); d.className = 'aiw-msg ' + cls; d.innerHTML = html; log.appendChild(d); log.scrollTop = log.scrollHeight; return d; }
    function send(q) {
      q = String(q || '').trim(); if (!q || busy) return;
      busy = true; add('aiw-q', esc(q));
      var wait = add('aiw-a', '思考中…');
      var ctx = ''; try { ctx = cfg.context ? String(cfg.context(q) || "") : ""; } catch (e) {}
      // app 可以用 handle(q) 接管某些输入（比如一句话记账），返回 Promise<html>；返回空就按普通聊天处理
      var custom = null; try { custom = cfg.handle ? cfg.handle(q, ctx) : null; } catch (e) {}
      (custom || ask('chat', q, ctx, history).then(function (a) {
        history.push({ q: q, a: a }); if (history.length > 4) history.shift(); return md(a);
      })).then(function (html) {
        wait.innerHTML = html;
      },function (e) { wait.className = 'aiw-msg aiw-err'; wait.textContent = e.message || 'AI 出错了'; })
        .then(function () { busy = false; log.scrollTop = log.scrollHeight; });
    }
    (cfg.chips || []).forEach(function (c) {
      var b = document.createElement('button'); b.type = 'button'; b.textContent = c.label;
      b.onclick = function () { send(typeof c.q === 'function' ? c.q() : c.q); };
      chips.appendChild(b);
    });
    p.querySelector('form').onsubmit = function (e) { e.preventDefault(); var q = ta.value; ta.value = ''; send(q); };
    ta.onkeydown = function (e) { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); p.querySelector('form').onsubmit(e); } };
    btn.onclick = function () { p.classList.toggle('open'); if (p.classList.contains('open')) ta.focus(); };
    p.querySelector('.aiw-head button').onclick = function () { p.classList.remove('open'); };
    document.body.appendChild(p); document.body.appendChild(btn);
  }

  window.AIWidget = { ask: ask, parseJSON: parseJSON, md: md, esc: esc, mount: mount };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount); else mount();
})();
