"""The connector's buttons: small pages Claude and ChatGPT show inside the
chat (the MCP Apps extension, io.modelcontextprotocol/ui, spec 2026-01-26),
so the user taps instead of typing.

    EXPERT_URI    find_wi_expert's card, the same as Wi's WhatsApp expert
                  card (picture, name, title, rating, price, why they fit):
                  [Ask {first name}] [Book a call] [Profile] open Wi's expert
                  page (chatting, booking and payment stay on Wi); [Another
                  expert] asks the assistant for a new one
    MENU_URI      wi_menu's card, when the user picks @Wi with no request:
                  what Wi does, as buttons - [AI interview], [Set up my Wi profile] (or
                  [Update my Wi profile] when Wi has one) [What
                  does Wi know about me?] and a box "What are you working
                  on?" with [Find me a Wi Expert]. Each button sends that
                  request into the chat (ui/message), so the assistant
                  answers and calls Wi's tools as usual
    INTERVIEW_URI wi_interview's card: the profile questions one at a time,
                  the assistant's likely answers as buttons, a box for their
                  own words, Skip; [Done] sends all answers as one message
    PROFILE_URI   show_wi_profile's draft: a tick box per item and
                  [Save to Wi] [Not now]; Save calls save_wi_profile directly
                  with the ticked items - no model in between

How it works: a tool names its page in _meta.ui.resourceUri; the host
reads the page (resources/read), shows it in a sandboxed frame and talks
to it over postMessage, JSON-RPC 2.0: ui/initialize, then
ui/notifications/tool-result with the tool's structuredContent. The page
calls tools/call (the host sends it to this server with the user's own
access token, so who the user is still comes only from the token),
ui/open-link and ui/message. Hosts without the extension ignore the _meta
and show the tool's text, so every tool still works as plain text.

The pages load nothing from outside except the expert's picture,
from Wi's own site (csp resourceDomains). All text is set with
textContent, never as HTML, and only https links are opened.
"""
import hashlib
from typing import Any

MIME_TYPE = "text/html;profile=mcp-app"


def resource_meta(image_origin: str | None = None) -> dict[str, Any]:
    """prefersBorder; and, for the expert card, the one origin its picture
    may load from (Wi's own site) - nothing else."""
    ui: dict[str, Any] = {"prefersBorder": True}
    meta: dict[str, Any] = {"ui": ui}
    if image_origin:
        ui["csp"] = {"resourceDomains": [image_origin]}
        # ChatGPT's older name for the same policy.
        meta["openai/widgetCSP"] = {"connect_domains": [], "resource_domains": [image_origin]}
    return meta


def tool_meta(uri: str) -> dict[str, Any]:
    """Links a tool to its page. "openai/outputTemplate" is ChatGPT's older
    name for the same field, for clients that predate the standard."""
    return {"ui": {"resourceUri": uri}, "openai/outputTemplate": uri}


# The postMessage bridge both pages share (no SDK: the protocol is small).
_BRIDGE = """
var Wi = (function () {
  // Two ways to talk to the host, same calls: ChatGPT's window.openai when it
  // is there, else the MCP Apps bridge (JSON-RPC over postMessage).
  var nextId = 1, pending = {}, onResult = null, lastResult = null, ready = false;
  function oa() { return window.openai || null; }
  function post(msg) { window.parent.postMessage(msg, '*'); }
  function request(method, params) {
    var id = nextId++;
    post({ jsonrpc: '2.0', id: id, method: method, params: params || {} });
    return new Promise(function (resolve, reject) {
      pending[id] = { resolve: resolve, reject: reject };
      setTimeout(function () {
        if (pending[id]) { delete pending[id]; reject(new Error('timeout')); }
      }, 30000);
    });
  }
  function notify(method, params) { post({ jsonrpc: '2.0', method: method, params: params || {} }); }
  function deliver(result) {
    if (!result) return;
    lastResult = result;
    if (onResult) onResult(result);
  }
  window.addEventListener('message', function (event) {
    if (event.source !== window.parent) return;
    var msg = event.data;
    if (!msg || msg.jsonrpc !== '2.0') return;
    if (msg.id !== undefined && msg.method === undefined) {
      var p = pending[msg.id];
      if (!p) return;
      delete pending[msg.id];
      if (msg.error) p.reject(new Error(msg.error.message || 'error')); else p.resolve(msg.result || {});
      return;
    }
    if (msg.method === 'ui/notifications/tool-result') {
      deliver((msg.params && msg.params.structuredContent) || {});
    } else if (msg.method === 'ui/notifications/host-context-changed' && msg.params) {
      theme(msg.params.theme);
    } else if (msg.method === 'ui/resource-teardown' && msg.id !== undefined) {
      post({ jsonrpc: '2.0', id: msg.id, result: {} });
    }
  });
  // ChatGPT fills window.openai.toolOutput, maybe after the page loaded.
  window.addEventListener('openai:set_globals', function () {
    var o = oa();
    if (o && o.theme) theme(o.theme);
    if (o && o.toolOutput && !lastResult) deliver(o.toolOutput);
  });
  function theme(name) { if (name === 'light' || name === 'dark') document.documentElement.dataset.theme = name; }
  function resize() {
    var h = Math.ceil(document.documentElement.getBoundingClientRect().height);
    var o = oa();
    if (o && typeof o.notifyIntrinsicHeight === 'function') { try { o.notifyIntrinsicHeight(h); } catch (e) {} }
    notify('ui/notifications/size-changed', { height: h });
  }
  function start(render) {
    onResult = render;
    var o = oa();
    if (o) { theme(o.theme); if (o.toolOutput) deliver(o.toolOutput); }
    if (lastResult) render(lastResult);
    request('ui/initialize', {
      appInfo: { name: 'Wi', version: '1.1.0' },
      appCapabilities: { availableDisplayModes: ['inline'] },
      protocolVersion: '2026-01-26'
    }).then(function (result) {
      theme(result && result.hostContext && result.hostContext.theme);
    }).catch(function () {}).then(function () {
      ready = true;
      notify('ui/notifications/initialized', {});
      if (window.ResizeObserver) new ResizeObserver(resize).observe(document.documentElement);
      resize();
    });
  }
  function failed(result) { return result && result.isError; }
  function openLink(url) {
    if (!/^https:\\/\\//.test(url || '')) return Promise.resolve();
    var o = oa();
    if (o && typeof o.openExternal === 'function') {
      try { o.openExternal({ href: url }); return Promise.resolve(); } catch (e) {}
    }
    return request('ui/open-link', { url: url }).then(function (r) {
      if (failed(r)) throw new Error('refused');
    }).catch(function () { window.open(url, '_blank', 'noopener'); });
  }
  function say(text) {
    var o = oa();
    if (o && typeof o.sendFollowUpMessage === 'function') return Promise.resolve(o.sendFollowUpMessage({ prompt: text }));
    return request('ui/message', { role: 'user', content: [{ type: 'text', text: text }] }).then(function (r) {
      if (failed(r)) throw new Error('refused');
    });
  }
  function tell(text) {
    return request('ui/update-model-context', { content: [{ type: 'text', text: text }] }).catch(function () {});
  }
  function callTool(name, args) {
    var o = oa();
    if (o && typeof o.callTool === 'function') return Promise.resolve(o.callTool(name, args));
    return request('tools/call', { name: name, arguments: args });
  }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }
  return { start: start, openLink: openLink, say: say, tell: tell, callTool: callTool, el: el, resize: resize };
})();
"""

_STYLE = """
:root { color-scheme: light dark; --bg: var(--color-background-primary, #fff); --fg: var(--color-text-primary, #111);
  --muted: var(--color-text-secondary, #6b6f76); --line: var(--color-border-primary, rgba(127,127,127,.22));
  --tile: rgba(127,127,127,.07); --tile-hover: rgba(127,127,127,.13); --accent: #1f7a4d; --accent-fg: #fff;
  --accent-soft: rgba(31,122,77,.12); }
:root[data-theme="light"] { color-scheme: light; }
:root[data-theme="dark"] { color-scheme: dark; --bg: var(--color-background-primary, #1a1a1a);
  --fg: var(--color-text-primary, #f2f2f2); --muted: var(--color-text-secondary, #a3a7ad); --accent: #3fb07a;
  --accent-fg: #06140c; --accent-soft: rgba(63,176,122,.16); }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { --bg: var(--color-background-primary, #1a1a1a);
  --fg: var(--color-text-primary, #f2f2f2); --muted: var(--color-text-secondary, #a3a7ad); --accent: #3fb07a;
  --accent-fg: #06140c; --accent-soft: rgba(63,176,122,.16); } }
* { box-sizing: border-box; }
html, body { margin: 0; background: transparent; color: var(--fg);
  font: 14px/1.45 var(--font-sans, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif); }
.card { padding: 16px 18px 18px; max-width: 640px; }
.brand { display: flex; align-items: center; gap: 8px; font-size: 12.5px; color: var(--muted); }
.mark { width: 22px; height: 22px; border-radius: 7px; background: var(--accent); color: var(--accent-fg);
  display: inline-flex; align-items: center; justify-content: center; font-weight: 700; font-size: 11px; }
.kicker { font-size: 12px; color: var(--muted); letter-spacing: .02em; }
h1 { font-size: 17px; line-height: 1.3; margin: 10px 0 0; }
.sub { color: var(--muted); margin: 3px 0 0; }
.why { margin: 10px 0 0; }
.head { display: flex; gap: 12px; align-items: center; }
.avatar { width: 56px; height: 56px; border-radius: 50%; object-fit: cover; flex: none; background: var(--line); }
.facts { margin: 3px 0 0; font-size: 13px; }
.row { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
button { font: inherit; font-weight: 600; border-radius: 999px; padding: 8px 14px; cursor: pointer;
  border: 1px solid var(--line); background: transparent; color: var(--fg); }
button:hover { background: var(--tile-hover); }
button.primary { background: var(--accent); color: var(--accent-fg); border-color: var(--accent); }
button.primary:hover { filter: brightness(1.06); }
button:disabled { opacity: .55; cursor: default; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 10px; margin-top: 14px; }
.tile { display: flex; gap: 12px; align-items: flex-start; text-align: left; border-radius: 14px; padding: 12px 14px;
  background: var(--tile); border: 1px solid var(--line); font-weight: 400; width: 100%; }
.tile:hover { background: var(--tile-hover); }
.tile.main { background: var(--accent-soft); border-color: transparent; }
.tile .icon { font-size: 18px; line-height: 1; margin-top: 2px; }
.tile b { display: block; font-size: 14px; }
.tile span { display: block; font-size: 12.5px; color: var(--muted); margin-top: 2px; }
.tile.busy { opacity: .6; }
.search { display: flex; gap: 8px; margin-top: 8px; }
.search input { flex: 1; min-width: 0; }
input.ask { width: 100%; font: inherit; padding: 9px 12px; border-radius: 10px; border: 1px solid var(--line);
  background: transparent; color: var(--fg); margin-top: 6px; }
.search input.ask { margin-top: 0; }
.section { margin-top: 18px; font-weight: 600; }
.chips { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
.chips button.on { background: var(--accent); color: var(--accent-fg); border-color: var(--accent); }
.step { font-size: 12px; color: var(--muted); margin-top: 2px; }
.bar { height: 4px; border-radius: 4px; background: var(--line); margin-top: 10px; overflow: hidden; }
.bar i { display: block; height: 100%; background: var(--accent); }
.note { color: var(--muted); font-size: 12.5px; margin: 12px 0 0; }
.error { color: #d0453a; }
ul { list-style: none; padding: 0; margin: 10px 0 0; }
li label { display: flex; gap: 8px; align-items: flex-start; padding: 5px 0; cursor: pointer; }
li input { margin-top: 3px; accent-color: var(--accent); }
details { margin-top: 10px; }
summary { cursor: pointer; color: var(--muted); }
.summary-text { white-space: pre-wrap; margin-top: 6px; }
"""


def _page(title: str, script: str) -> str:
    return (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{title}</title><style>{_STYLE}</style></head>"
        f"<body><div class=\"card\" id=\"root\"></div><script>{_BRIDGE}{script}</script></body></html>"
    )


_EXPERT_SCRIPT = """
(function () {
  var root = document.getElementById('root'), el = Wi.el;
  function render(r) {
    root.textContent = '';
    if (!r.found || !r.link) {
      root.appendChild(el('div', 'kicker', 'Wi Expert'));
      root.appendChild(el('p', 'sub', 'No Wi Expert fits this yet.'));
      Wi.resize();
      return;
    }
    var name = r.name || 'this expert', first = r.first_name || name;
    var head = el('div', 'head');
    if (/^https:\\/\\//.test(r.image_url || '')) {
      var img = el('img', 'avatar'); img.alt = ''; img.src = r.image_url;
      img.onerror = function () { img.remove(); Wi.resize(); };
      img.onload = Wi.resize;
      head.appendChild(img);
    }
    var who = el('div');
    who.appendChild(el('div', 'kicker', 'Wi Expert'));
    who.appendChild(el('h1', null, name));
    if (r.title) who.appendChild(el('p', 'sub', r.title));
    var facts = [];
    if (r.rating) facts.push('\u2b50 ' + r.rating + (r.reviews ? ' (' + r.reviews + ')' : ''));
    if (r.price) facts.push(r.price + (r.price_unit ? ' / ' + r.price_unit : ''));
    if (r.years) facts.push(r.years + ' yrs');
    if (facts.length) who.appendChild(el('p', 'facts', facts.join(' \u00b7 ')));
    head.appendChild(who);
    root.appendChild(head);
    if (r.why) root.appendChild(el('p', 'why', r.why));
    var row = el('div', 'row');
    var ask = el('button', 'primary', 'Ask ' + first);
    ask.onclick = function () { Wi.openLink(r.link); };
    var book = el('button', null, 'Book a call');
    book.onclick = function () { Wi.openLink(r.book_link || r.link); };
    row.appendChild(ask); row.appendChild(book);
    if (r.profile_link) {
      var prof = el('button', null, 'Profile');
      prof.onclick = function () { Wi.openLink(r.profile_link); };
      row.appendChild(prof);
    }
    var other = el('button', null, 'Another expert');
    other.onclick = function () {
      other.disabled = true;
      Wi.say('Find me a different Wi Expert for this.').catch(function () { other.disabled = false; });
    };
    row.appendChild(other);
    root.appendChild(row);
    root.appendChild(el('p', 'note', 'Chatting, booking and payment happen on Wi.'));
    Wi.resize();
  }
  Wi.start(render);
})();
"""

_PROFILE_SCRIPT = """
(function () {
  var root = document.getElementById('root'), el = Wi.el;
  function render(r) {
    root.textContent = '';
    var items = r.items || [];
    root.appendChild(el('div', 'kicker', 'Your Wi profile'));
    root.appendChild(el('h1', null, 'Untick anything Wi should not keep'));
    var list = el('ul'), boxes = [];
    items.forEach(function (text) {
      var li = el('li'), label = el('label'), box = el('input');
      box.type = 'checkbox'; box.checked = true;
      label.appendChild(box); label.appendChild(el('span', null, text));
      li.appendChild(label); list.appendChild(li); boxes.push([box, text]);
    });
    root.appendChild(list);
    var keepSummary = null;
    if (r.summary) {
      var d = el('details'), s = el('summary', null, 'About you (summary) ');
      d.appendChild(s);
      var line = el('label'); keepSummary = el('input'); keepSummary.type = 'checkbox'; keepSummary.checked = true;
      line.appendChild(keepSummary); line.appendChild(el('span', null, ' Save this summary too'));
      d.appendChild(line); d.appendChild(el('div', 'summary-text', r.summary));
      d.addEventListener('toggle', Wi.resize);
      root.appendChild(d);
    }
    var row = el('div', 'row'), save = el('button', 'primary', 'Save to Wi'), later = el('button', null, 'Not now');
    var note = el('p', 'note', 'Wi uses this on WhatsApp and to pick better experts.');
    save.onclick = function () {
      var chosen = boxes.filter(function (b) { return b[0].checked; }).map(function (b) { return b[1]; });
      var summary = keepSummary && keepSummary.checked ? r.summary : '';
      if (!chosen.length && !summary) { note.textContent = 'Tick at least one thing to save.'; return; }
      save.disabled = later.disabled = true; note.textContent = 'Saving...';
      Wi.callTool('save_wi_profile', { summary: summary, items: chosen }).then(function (res) {
        var out = (res && res.structuredContent) || {};
        if (res && res.isError) throw new Error('error');
        var saved = (out.saved || []).length, skipped = out.not_saved || [];
        note.textContent = 'Saved to Wi: ' + saved + (saved === 1 ? ' item' : ' items')
          + (out.summary_saved ? ' and your summary.' : '.')
          + (skipped.length ? ' Not saved: ' + skipped.length + '.' : '');
        Wi.tell('The user tapped Save to Wi. Saved ' + saved + ' items' + (out.summary_saved ? ' and the summary' : '')
          + (skipped.length ? '; not saved: ' + JSON.stringify(skipped) : '') + '.');
        Wi.resize();
      }).catch(function () {
        save.disabled = later.disabled = false;
        note.textContent = "Wi couldn't save that just now - nothing was changed. Try again.";
      });
    };
    later.onclick = function () {
      save.disabled = later.disabled = true; note.textContent = 'Nothing was saved.';
      Wi.tell('The user tapped Not now: nothing was saved to Wi.');
    };
    row.appendChild(save); row.appendChild(later);
    root.appendChild(row); root.appendChild(note);
    Wi.resize();
  }
  Wi.start(render);
})();
"""

_MENU_SCRIPT = """
(function () {
  var root = document.getElementById('root'), el = Wi.el;
  function act(node, text, status) {
    node.disabled = true; node.classList.add('busy');
    status.className = 'note'; status.textContent = 'Sending to the chat...';
    Wi.say(text).then(function () {
      status.textContent = 'Sent - see the reply below.';
    }).catch(function () {
      node.disabled = false; node.classList.remove('busy');
      status.className = 'note error'; status.textContent = "Couldn't send that. Type it instead: \\u201c" + text + "\\u201d";
      Wi.resize();
    });
  }
  function tile(icon, title, line, main) {
    var b = el('button', 'tile' + (main ? ' main' : ''));
    b.appendChild(el('div', 'icon', icon));
    var t = el('div'); t.appendChild(el('b', null, title)); t.appendChild(el('span', null, line));
    b.appendChild(t);
    return b;
  }
  function render(r) {
    var profile = (r && r.profile) || {};
    var has = !!profile.has_profile;
    var label = has ? 'Update my Wi profile' : 'Set up my Wi profile';
    root.textContent = '';
    var brand = el('div', 'brand'); brand.appendChild(el('span', 'mark', 'Wi')); brand.appendChild(el('span', null, 'Wi'));
    root.appendChild(brand);
    root.appendChild(el('h1', null, 'What would you like to do?'));
    var status = el('p', 'note', has
      ? 'Wi knows ' + (profile.items || 0) + ' things about you' + (profile.updated ? ' \\u00b7 updated ' + profile.updated : '') + '.'
      : 'A short interview, then you choose what Wi keeps.');
    var tiles = el('div', 'tiles');
    var interview = tile('\\ud83c\\udf99\\ufe0f', 'AI interview', has
      ? '2 minutes: Wi asks what\\u2019s new, you tap answers' : '2 minutes: Wi asks, you tap answers, you approve', true);
    interview.onclick = function () {
      act(interview, has ? 'Interview me to update my Wi profile' : 'Interview me to set up my Wi profile', status);
    };
    var setup = tile('\\u270d\\ufe0f', label, 'Wi drafts it from what it knows - you approve it');
    setup.onclick = function () { act(setup, label, status); };
    var know = tile('\\ud83d\\udc41\\ufe0f', 'What Wi knows', 'See everything Wi remembers about you');
    know.onclick = function () { act(know, 'What does Wi know about me?', status); };
    tiles.appendChild(interview); tiles.appendChild(setup); tiles.appendChild(know);
    root.appendChild(tiles);
    root.appendChild(el('div', 'section', 'Talk to a Wi Expert'));
    var search = el('div', 'search');
    var box = el('input', 'ask'); box.placeholder = 'Interview prep, a trip, a tax question...'; box.maxLength = 300;
    var find = el('button', 'primary', 'Find');
    function findExpert() {
      var what = box.value.trim();
      if (!what) { box.focus(); return; }
      act(find, 'Find me a Wi Expert for: ' + what, status);
    }
    find.onclick = findExpert;
    box.addEventListener('keydown', function (e) { if (e.key === 'Enter') findExpert(); });
    search.appendChild(box); search.appendChild(find);
    root.appendChild(search);
    root.appendChild(status);
    Wi.resize();
  }
  render({});
  Wi.start(render);
})();
"""

_INTERVIEW_SCRIPT = """
(function () {
  var root = document.getElementById('root'), el = Wi.el;
  var questions = [], answers = [], at = 0;
  function finish() {
    var lines = ['My answers for my Wi profile:'];
    questions.forEach(function (q, i) { lines.push('- ' + q.question + ' ' + (answers[i] || '(skipped)')); });
    root.textContent = '';
    root.appendChild(el('div', 'kicker', 'Your Wi profile'));
    root.appendChild(el('h1', null, 'Thanks - drafting your profile'));
    root.appendChild(el('p', 'note', "You'll see it next, and nothing is saved until you tap Save to Wi."));
    Wi.resize();
    Wi.say(lines.join('\\n')).catch(function () { show(); });
  }
  function next(value) { answers[at] = value; at += 1; if (at >= questions.length) finish(); else show(); }
  function show() {
    var q = questions[at];
    root.textContent = '';
    root.appendChild(el('div', 'kicker', 'Your Wi profile'));
    root.appendChild(el('div', 'step', 'Question ' + (at + 1) + ' of ' + questions.length));
    root.appendChild(el('h1', null, q.question));
    var picked = [], chips = el('div', 'chips');
    (q.options || []).forEach(function (o) {
      var b = el('button', null, o);
      b.onclick = function () {
        if (!q.multi) { next(o); return; }
        var i = picked.indexOf(o);
        if (i >= 0) picked.splice(i, 1); else picked.push(o);
        b.classList.toggle('on', i < 0);
      };
      chips.appendChild(b);
    });
    root.appendChild(chips);
    var box = el('input', 'ask'); box.placeholder = q.options && q.options.length ? 'Or in your own words' : 'Your answer';
    box.maxLength = 300;
    root.appendChild(box);
    var row = el('div', 'row');
    var go = el('button', 'primary', at + 1 >= questions.length ? 'Done' : 'Next');
    go.onclick = function () {
      var parts = picked.slice(), own = box.value.trim();
      if (own) parts.push(own);
      if (!parts.length) { box.focus(); return; }
      next(parts.join('; '));
    };
    box.addEventListener('keydown', function (e) { if (e.key === 'Enter') go.onclick(); });
    var skip = el('button', null, 'Skip');
    skip.onclick = function () { next(''); };
    row.appendChild(go); row.appendChild(skip);
    root.appendChild(row);
    Wi.resize();
  }
  Wi.start(function (r) {
    questions = (r.questions || []).filter(function (q) { return q && q.question; });
    answers = []; at = 0;
    if (questions.length) show();
  });
})();
"""

EXPERT_HTML = _page("Wi Expert", _EXPERT_SCRIPT)
INTERVIEW_HTML = _page("Your Wi profile", _INTERVIEW_SCRIPT)
MENU_HTML = _page("Wi", _MENU_SCRIPT)
PROFILE_HTML = _page("Your Wi profile", _PROFILE_SCRIPT)


# ChatGPT keeps a page's _meta (its csp) with it: change this when resource_meta changes.
META_VERSION = "2"


def _uri(name: str, page: str) -> str:
    """The page's address, with a fingerprint of its content: ChatGPT keeps
    a page by its address, so a changed page needs a new one or users go on
    seeing the old copy (live 2026-12-07: the fixed buttons never arrived)."""
    return f"ui://wi/{name}-{hashlib.sha256((META_VERSION + page).encode()).hexdigest()[:10]}.html"


EXPERT_URI = _uri("expert-card", EXPERT_HTML)
PROFILE_URI = _uri("profile-review", PROFILE_HTML)
MENU_URI = _uri("menu", MENU_HTML)
INTERVIEW_URI = _uri("profile-interview", INTERVIEW_HTML)
