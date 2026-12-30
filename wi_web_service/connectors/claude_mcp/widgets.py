"""The connector's cards: small pages ChatGPT and Claude show inside the
chat (the MCP Apps extension, io.modelcontextprotocol/ui, spec 2026-01-26).

    EXPERT_URI    find_wi_expert's card, the same as Wi's WhatsApp expert
                  card (picture, name, title, rating, price) with "Why for
                  you": one [Chat with {first name}] button opening
                  Wi's expert page (chatting, booking and payment stay on
                  Wi). The card's data comes in the result's _meta, which
                  only the card sees, so the assistant can't redraw it
    MENU_URI      wi_menu's card for @Wi: "What do you need help with?",
                  a box, [Find an expert] and example topics

Both carry the Wi logo. How it works: a tool names its page in
_meta.ui.resourceUri; the host reads the page (resources/read), shows it
in a sandboxed frame and talks to it over postMessage, JSON-RPC 2.0
(ui/initialize, ui/notifications/tool-result, ui/message, ui/open-link).
In ChatGPT the page uses window.openai first. Hosts without the extension
show the tool's text instead.

The pages load nothing from outside except images (the logo, expert
pictures) from the connector's own host (csp resourceDomains). All text is
set with textContent, never as HTML, and only https links are opened.
"""
import hashlib
import html
import json
from typing import Any

MIME_TYPE = "text/html;profile=mcp-app"
CARD_KEY = "wi/card"        # the card's data in the tool result's _meta (the bridge reads the same key)
LOGO_PATH = "/static/wi-logo.png"
# Added to image URLs the cards load: Cloudflare kept the old same-origin
# copies of these files (live 2026-12-08), and a new query is a new copy.
# Change it if their headers change again.
IMAGE_VERSION = "2"
_HOST = "__WI_HOST__"                  # the connector's origin, filled in when served


def resource_meta(image_origin: str, describes: str = "") -> dict[str, Any]:
    """prefersBorder off (owner, 2026-12-30: "no border line"), the one origin the cards may load images from, and -
    for ChatGPT - what the card already shows, so its reply doesn't show it
    again (live 2026-12-08: ChatGPT added its own copy of the expert with an
    unrelated photo under Wi's card)."""
    meta: dict[str, Any] = {
        "ui": {"prefersBorder": False, "csp": {"resourceDomains": [image_origin]}},
        # ChatGPT's older name for the same policy.
        "openai/widgetCSP": {"connect_domains": [], "resource_domains": [image_origin]},
    }
    if describes:
        meta["openai/widgetDescription"] = describes
    return meta


EXPERT_SHOWN = ("Wi's card above already shows this expert to the user: picture, name, title, rating, price, why "
                "they fit, and buttons to chat or book. Don't show the expert again - no name card, picture, image, "
                "price or link in your reply. Answer their question, then at most one short line pointing to the "
                "card.")


def tool_meta(uri: str) -> dict[str, Any]:
    """Links a tool to its page. "openai/outputTemplate" is ChatGPT's older
    name for the same field."""
    return {"ui": {"resourceUri": uri}, "openai/outputTemplate": uri}


_BRIDGE = """
var Wi = (function () {
  // Two ways to talk to the host, same calls: ChatGPT's window.openai when it
  // is there, else the MCP Apps bridge (JSON-RPC over postMessage).
  var nextId = 1, pending = {}, onResult = null, lastResult = null, ready = false;
  function oa() { return window.openai || null; }
  // The card's data travels in the result's _meta, which only the card sees
  // (ChatGPT: toolResponseMetadata) - so the assistant can't redraw it.
  var CARD_KEY = 'wi/card';
  // Both parts of a result, merged: the essentials (structuredContent /
  // toolOutput) and the extras only the card sees (_meta / toolResponseMetadata).
  // Hosts may send them separately or late (live 2026-12-08: ChatGPT's card
  // got the essentials without the _meta part).
  function merged(main, meta) {
    var out = {}, k;
    for (k in (main || {})) out[k] = main[k];
    var extra = meta && meta[CARD_KEY];
    for (k in (extra || {})) out[k] = extra[k];
    return out;
  }
  function fromOpenAI(o) {
    if (!o.toolOutput && !o.toolResponseMetadata) return null;
    return merged(o.toolOutput, o.toolResponseMetadata);
  }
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
    var next = {}, k;
    for (k in (lastResult || {})) next[k] = lastResult[k];
    for (k in result) next[k] = result[k];
    lastResult = next;
    if (onResult) onResult(next);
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
      var p = msg.params || {};
      deliver(merged(p.structuredContent, p._meta));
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
    if (o) deliver(fromOpenAI(o));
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
    if (o) { theme(o.theme); deliver(fromOpenAI(o)); }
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
  function brand(label) {
    var b = el('div', 'brand'), logo = el('img', 'logo');
    logo.alt = ''; logo.src = document.body.dataset.logo || '';
    logo.onerror = function () { logo.remove(); };
    b.appendChild(logo); b.appendChild(el('b', null, 'Wi'));
    if (label) b.appendChild(el('span', null, '\\u00b7 ' + label));
    return b;
  }
  return { start: start, openLink: openLink, say: say, tell: tell, callTool: callTool, failed: failed, el: el, resize: resize,
           brand: brand };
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
  font: 14px/1.55 var(--font-sans, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif); }
/* No border (owner, 2026-12-30): flush with the chat's text, room above and below, nothing cramped. */
.card { padding: 10px 2px 14px; max-width: 600px; }
.brand { display: flex; align-items: center; gap: 8px; font-size: 12.5px; color: var(--muted); }
.logo { width: 22px; height: 22px; border-radius: 6px; object-fit: contain; flex: none; }
.brand b { color: var(--fg); font-weight: 600; }
.examples { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }
.examples button { font-weight: 500; font-size: 12.5px; padding: 5px 11px; }
.kicker { font-size: 12px; color: var(--muted); letter-spacing: .02em; }
h1 { font-size: 18px; line-height: 1.3; margin: 14px 0 0; }
.sub { color: var(--muted); margin: 4px 0 0; }
.label { margin: 18px 0 0; font-size: 12px; font-weight: 600; color: var(--muted); letter-spacing: .02em; }
.why { margin: 4px 0 0; max-width: 54ch; }
.head { display: flex; gap: 14px; align-items: center; }
.avatar { width: 56px; height: 56px; border-radius: 50%; object-fit: cover; flex: none; background: var(--line); }
.facts { margin: 6px 0 0; font-size: 13px; color: var(--muted); }
.row { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 20px; }
button { font: inherit; font-weight: 600; border-radius: 999px; padding: 9px 18px; cursor: pointer;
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
.note { color: var(--muted); font-size: 12.5px; margin: 14px 0 0; }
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
        f"<body data-logo=\"{_HOST}{LOGO_PATH}?v={IMAGE_VERSION}\"><div class=\"card\" id=\"root\"></div>"
        f"<script>{_BRIDGE}{script}</script></body></html>"
    )


_EXPERT_SCRIPT = """
(function () {
  var root = document.getElementById('root'), el = Wi.el;
  // Introduced (owner, 2026-12-29): the chat with the expert is open on Wi.
  function introduced(link, first) {
    root.textContent = '';
    root.appendChild(Wi.brand('Wi Expert'));
    root.appendChild(el('h1', null, first ? 'You’re introduced to ' + first : 'You’re introduced'));
    root.appendChild(el('p', 'sub', (first || 'The expert') + ' has your message. Keep talking there, and book a consultation when you’re ready.'));
    var row = el('div', 'row');
    var open = el('button', 'primary', first ? 'Open chat with ' + first : 'Open your chat');
    open.onclick = function () { Wi.openLink(link); };
    row.appendChild(open);
    root.appendChild(row);
    root.appendChild(el('p', 'note', 'Chatting, booking and payment happen on Wi.'));
    Wi.resize();
  }
  function render(r) {
    root.textContent = '';
    if (r.introduced && r.chat_link) { introduced(r.chat_link, r.first_name); return; }
    if (!r.found || !r.link) {
      root.appendChild(Wi.brand('Wi Expert'));
      // Found, details still on their way - or really none.
      root.appendChild(el('p', 'sub', r.found ? 'Loading your expert...' : 'No Wi Expert fits this yet.'));
      Wi.resize();
      return;
    }
    var name = r.name || 'this expert', first = r.first_name || name;
    root.appendChild(Wi.brand('Wi Expert for you'));
    var head = el('div', 'head');
    if (/^https:\\/\\//.test(r.image_url || '')) {
      var img = el('img', 'avatar'); img.alt = ''; img.src = r.image_url;
      img.onerror = function () { img.remove(); Wi.resize(); };
      img.onload = Wi.resize;
      head.appendChild(img);
    }
    var who = el('div');
    who.appendChild(el('h1', null, name));
    if (r.title) who.appendChild(el('p', 'sub', r.title));
    var facts = [];
    if (r.rating) facts.push('\u2b50 ' + r.rating + (r.reviews ? ' (' + r.reviews + ')' : ''));
    if (r.price) facts.push(r.price + (r.price_unit ? ' / ' + r.price_unit : ''));
    if (r.years) facts.push(r.years + ' yrs');
    if (facts.length) who.appendChild(el('p', 'facts', facts.join(' \u00b7 ')));
    head.appendChild(who);
    root.appendChild(head);
    if (r.why) {
      // A small label on its own line, then the reason: easier to read than one run-on line.
      root.appendChild(el('p', 'label', 'Why for you'));
      root.appendChild(el('p', 'why', r.why));
    }
    var row = el('div', 'row');
    // One button (owner, 2026-12-30): the expert's Wi profile, where they chat and book.
    // Live: a card button calling introduce_me did open the chat, but ChatGPT doesn't hand the
    // card the result's link, so the card looked broken.
    // "Chat with {first name}" (owner, 2026-12-30): their Wi page with the chat open.
    var open = el('button', 'primary', 'Chat with ' + first);
    open.onclick = function () { Wi.openLink(r.link || r.profile_link); };
    row.appendChild(open);
    root.appendChild(row);
    root.appendChild(el('p', 'note', 'Chatting, booking and payment happen on Wi.'));
    Wi.resize();
  }
  Wi.start(render);
})();
"""

# The prompt a user sends to their assistant to build a rich Wi profile (owner, 2026-12-30:
# "first write a prompt which we can provide them, then we get a lot of details about the user,
# which later the user can publish"). The Wi card's "Build my Wi profile" button sends it as the
# user's own message; the assistant drafts, shows it, and publishes only after they say yes.
PROFILE_PROMPT = (
    "Build my Wi profile. From everything you know about me - your memory and our past chats - write a "
    "detailed profile of me for Wi, my personal assistant, so it understands me and finds me the right experts. "
    "Cover what you know of:\n"
    "1. Work: my role, field or company, seniority, what I work on most, current projects.\n"
    "2. Background: education, skills, languages, how my career got here.\n"
    "3. Goals: what I'm working towards this year and longer term, and where I'm stuck.\n"
    "4. Health, fitness, money and travel: only what I chose to share with you.\n"
    "5. People who matter to me: first names and how they're related.\n"
    "6. Everyday life: routine, food and diet, hobbies, likes and dislikes.\n"
    "7. How I like to be helped: tone, length, language, what annoys me.\n"
    "Skip anything you're not sure of. Leave out passwords, codes, money amounts, card, account or ID numbers, "
    "full addresses, phone numbers and emails. Show me the summary and the list of short facts first, and "
    "publish it to Wi only after I say yes."
)


_MENU_SCRIPT = """
(function () {
  var root = document.getElementById('root'), el = Wi.el;
  var EXAMPLES = ['Interview prep', 'Planning a trip', 'A tax question', 'A health worry', 'Starting a business'];
  root.appendChild(Wi.brand('Real experts you can talk to'));
  root.appendChild(el('h1', null, 'What do you need help with?'));
  var search = el('div', 'search');
  var box = el('input', 'ask'); box.placeholder = 'e.g. preparing for a system design interview'; box.maxLength = 300;
  var find = el('button', 'primary', 'Find an expert');
  var status = el('p', 'note', 'Wi picks the right person for you and says why. Chat or book a consultation on Wi.');
  function go() {
    var what = box.value.trim();
    if (!what) { box.focus(); return; }
    find.disabled = true; status.className = 'note'; status.textContent = 'Finding your expert...';
    Wi.say('Find me a Wi Expert for: ' + what).then(function () {
      status.textContent = 'Sent - your expert is on the way below.';
    }).catch(function () {
      find.disabled = false; status.className = 'note error';
      status.textContent = "Couldn't send that. Type it instead: Find me a Wi Expert for " + what;
      Wi.resize();
    });
  }
  find.onclick = go;
  box.addEventListener('keydown', function (e) { if (e.key === 'Enter') go(); });
  search.appendChild(box); search.appendChild(find);
  root.appendChild(search);
  var ex = el('div', 'examples');
  EXAMPLES.forEach(function (t) {
    var b = el('button', null, t);
    b.onclick = function () { box.value = t; box.focus(); };
    ex.appendChild(b);
  });
  root.appendChild(ex);
  root.appendChild(status);
  // Build my Wi profile: sends PROFILE_PROMPT as the user's message (owner, 2026-12-30).
  root.appendChild(el('p', 'section', 'Let Wi know you'));
  var build = el('button', null, 'Build my Wi profile');
  var built = el('p', 'note', 'Your assistant writes what it knows about you. You check it before anything goes to Wi.');
  build.onclick = function () {
    build.disabled = true;
    Wi.say(__PROFILE_PROMPT__).then(function () {
      built.textContent = 'Sent - your draft profile is on the way below.';
    }).catch(function () {
      build.disabled = false; built.className = 'note error';
      built.textContent = "Couldn't send that. Type: Build my Wi profile";
      Wi.resize();
    });
  };
  var buildRow = el('div', 'row'); buildRow.appendChild(build);
  root.appendChild(buildRow);
  root.appendChild(built);
  Wi.resize();
  Wi.start(function () {});
})();
"""

_EXPERT_PAGE = _page("Wi Expert", _EXPERT_SCRIPT)
_MENU_SCRIPT = _MENU_SCRIPT.replace("__PROFILE_PROMPT__", json.dumps(PROFILE_PROMPT).replace("</", "<\\/"))
_MENU_PAGE = _page("Wi", _MENU_SCRIPT)

# ChatGPT keeps a page and its _meta (csp) by address: change this when resource_meta changes.
META_VERSION = "6"


def _uri(name: str, page: str) -> str:
    """The page's address, with a fingerprint of its content: ChatGPT keeps
    a page by its address, so a changed page needs a new one or users go on
    seeing the old copy (live 2026-12-07: the fixed buttons never arrived)."""
    return f"ui://wi/{name}-{hashlib.sha256((META_VERSION + page).encode()).hexdigest()[:10]}.html"


EXPERT_URI = _uri("expert-card", _EXPERT_PAGE)
MENU_URI = _uri("menu", _MENU_PAGE)


def _served(page: str, origin: str) -> str:
    return page.replace(_HOST, html.escape(origin.rstrip("/"), quote=True))


def expert_html(origin: str) -> str:
    return _served(_EXPERT_PAGE, origin)


def menu_html(origin: str) -> str:
    return _served(_MENU_PAGE, origin)
