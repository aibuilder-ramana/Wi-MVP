"""Wi Expert pages, opened from the expert cards Wi sends on WhatsApp.

  GET  /expert/{token}         the expert: who they are and why Wi picked them
  GET  /expert/{token}/answer  their digital twin's answer to the user's question
  POST /expert/{token}/pay     mock payment that unlocks talking to them

{token} is an ExpertRecommendation row (see wi_super_root's
recommendations/expert.py): 22 random characters, valid for 24 hours. The
pages need no sign-in because they are opened from WhatsApp; the token is
the access check. Payment is a demo: nothing is charged and no card details
are asked for.
"""
from datetime import UTC, datetime, timezone
from html import escape
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, JSONResponse

from wi_common.db.models import ExpertRecommendation
from wi_common.db.session import db_manager
from wi_common.experts import Expert, avatar_url, get_expert, twin_answer

router = APIRouter(prefix="/expert", tags=["expert"])

# Every mock expert's chat opens WhatsApp to this stand-in number (the same
# one Circle's demo cards use): there is no real person behind them yet.
DEMO_CONTACT_NUMBER = "16509067224"


async def _load(token: str) -> ExpertRecommendation | None:
    if not token or len(token) > 32:
        return None
    async with db_manager.session() as session:
        rec = await session.get(ExpertRecommendation, token)
    if rec is None or rec.expires_at < datetime.now(UTC) or get_expert(rec.expert_id) is None:
        return None
    return rec


def chat_url(expert: Expert, question: str) -> str:
    text = f"Hi {expert.first_name}, Wi connected us. I'd like to talk about: {question}"
    return f"https://wa.me/{DEMO_CONTACT_NUMBER}?text={quote(text)}"


@router.get("/{token}", response_class=HTMLResponse, response_model=None)
async def expert_page(token: str) -> HTMLResponse:
    rec = await _load(token)
    if rec is None:
        return HTMLResponse(render_not_found(), status_code=404)
    expert = get_expert(rec.expert_id)
    if expert is None:
        return HTMLResponse(render_not_found(), status_code=404)
    return HTMLResponse(render_profile(rec, expert))


@router.get("/{token}/answer", response_class=HTMLResponse, response_model=None)
async def expert_answer_page(token: str) -> HTMLResponse:
    rec = await _load(token)
    if rec is None:
        return HTMLResponse(render_not_found(), status_code=404)
    expert = get_expert(rec.expert_id)
    if expert is None:
        return HTMLResponse(render_not_found(), status_code=404)
    return HTMLResponse(render_answer(rec, expert, twin_answer(expert, rec.question)))


@router.post("/{token}/pay", response_model=None)
async def expert_pay(token: str) -> JSONResponse | dict[str, object]:
    rec = await _load(token)
    if rec is None:
        return JSONResponse(status_code=404, content={"detail": "This link has expired."})
    if rec.paid_at is None:
        async with db_manager.session() as session:
            row = await session.get(ExpertRecommendation, token)
            if row is not None:
                row.paid_at = datetime.now(UTC)
    expert = get_expert(rec.expert_id)
    if expert is None:
        return JSONResponse(status_code=404, content={"detail": "This link has expired."})
    return {"paid": True, "chat_url": chat_url(expert, rec.question)}


# ---------------------------------------------------------------- rendering

_STYLE = """
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700&family=Source+Serif+4:opsz,wght@8..60,600&display=swap" rel="stylesheet">
<style>
  :root {
    --ink: #0f2436; --ink-2: #4b5a66; --muted: #8a949c; --line: rgba(15,36,54,.1);
    --bg: #f7f6f2; --card: #ffffff; --green: #5b8f13; --green-bg: #eef7ee; --amber: #b7791f;
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--ink); font-family: 'Poppins', system-ui, sans-serif;
    -webkit-font-smoothing: antialiased; }
  a { color: inherit; }
  .wrap { max-width: 640px; margin: 0 auto; padding: 20px 16px 120px; }
  .top { display: flex; align-items: center; justify-content: space-between; margin-bottom: 22px; }
  .brand { display: flex; align-items: center; gap: 8px; font-family: 'Source Serif 4', Georgia, serif;
    font-size: 20px; font-weight: 600; text-decoration: none; }
  .tag { font-size: 11px; font-weight: 600; letter-spacing: .06em; text-transform: uppercase; color: var(--green);
    background: var(--green-bg); padding: 4px 10px; border-radius: 999px; }
  .back { font-size: 13px; color: var(--ink-2); text-decoration: none; display: inline-flex; gap: 6px; margin-bottom: 14px; }
  .card { background: var(--card); border: 1px solid var(--line); border-radius: 20px; padding: 22px; }
  .card + .card { margin-top: 14px; }
  .hero { display: flex; gap: 16px; align-items: center; }
  .avatar { width: 76px; height: 76px; border-radius: 50%; background: #e9eef3; flex: none; object-fit: cover; }
  .avatar.sm { width: 40px; height: 40px; }
  h1 { font-family: 'Source Serif 4', Georgia, serif; font-size: 25px; line-height: 1.15; margin: 0; }
  .title { font-size: 14px; color: var(--ink-2); margin-top: 3px; }
  .meta { font-size: 12.5px; color: var(--muted); margin-top: 6px; display: flex; flex-wrap: wrap; gap: 4px 12px; }
  .stars { color: var(--amber); font-weight: 600; }
  .stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin-top: 18px; }
  .stat { background: var(--bg); border-radius: 14px; padding: 10px 6px; text-align: center; min-width: 0; overflow-wrap: anywhere; }
  .stat b { display: block; font-size: 16px; }
  .stat span { font-size: 11px; color: var(--muted); }
  .why { background: var(--green-bg); border-radius: 16px; padding: 16px 18px; margin-top: 18px; }
  .why-label { font-size: 11px; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; color: var(--green); }
  .why p { margin: 6px 0 0; font-size: 15px; line-height: 1.5; }
  .section-label { font-size: 12px; font-weight: 600; color: var(--muted); text-transform: uppercase; letter-spacing: .06em; margin: 0 0 10px; }
  .bio { font-size: 14.5px; line-height: 1.6; color: var(--ink-2); margin: 0; }
  ul.creds { list-style: none; padding: 0; margin: 0; display: grid; gap: 9px; }
  ul.creds li { display: flex; gap: 10px; font-size: 14px; line-height: 1.4; }
  ul.creds li::before { content: "\\2713"; color: var(--green); font-weight: 700; flex: none; }
  .chips { display: flex; flex-wrap: wrap; gap: 8px; }
  .chip { font-size: 12.5px; border: 1px solid var(--line); border-radius: 999px; padding: 5px 12px; color: var(--ink-2); }
  .btn { display: flex; align-items: center; justify-content: center; gap: 8px; width: 100%; border: none;
    border-radius: 14px; padding: 15px 18px; font-family: inherit; font-size: 15px; font-weight: 600;
    cursor: pointer; text-decoration: none; transition: background .15s, transform .05s; }
  .btn:active { transform: scale(.99); }
  .btn-primary { background: var(--ink); color: #fff; }
  .btn-primary:hover { background: #1c3a55; }
  .btn-green { background: #25a244; color: #fff; }
  .btn-green:hover { background: #1f8c3a; }
  .btn-ghost { background: transparent; color: var(--ink); border: 1px solid rgba(15,36,54,.18); }
  .btn-ghost:hover { background: rgba(15,36,54,.04); }
  .btn[disabled] { opacity: .6; cursor: default; }
  .actions { display: grid; gap: 10px; margin-top: 18px; }
  .price-note { text-align: center; font-size: 12.5px; color: var(--muted); margin-top: 2px; }
  .ask { display: flex; justify-content: flex-end; margin: 4px 0 16px; }
  .ask-bubble { background: var(--ink); color: #fff; border-radius: 18px 18px 4px 18px; padding: 12px 16px;
    font-size: 14.5px; line-height: 1.5; max-width: 88%; white-space: pre-wrap; }
  .twin-head { display: flex; gap: 12px; align-items: center; margin-bottom: 14px; }
  .twin-name { font-weight: 600; font-size: 15px; }
  .twin-badge { display: inline-flex; align-items: center; gap: 5px; font-size: 11.5px; font-weight: 600;
    color: #6a4bc4; background: #f1ecff; border-radius: 999px; padding: 3px 9px; margin-top: 3px; }
  .answer { font-size: 15px; line-height: 1.65; }
  .answer p { margin: 0 0 12px; }
  .answer ul { margin: 0 0 12px; padding-left: 20px; }
  .answer li { margin-bottom: 7px; }
  .caret { display: inline-block; width: 7px; height: 16px; background: var(--ink); vertical-align: -2px;
    margin-left: 2px; animation: blink 1s steps(1) infinite; }
  @keyframes blink { 50% { opacity: 0; } }
  .disclaimer { font-size: 12px; line-height: 1.5; color: var(--muted); border-top: 1px solid var(--line);
    padding-top: 12px; margin-top: 6px; }
  .talk { display: flex; gap: 14px; align-items: center; }
  .talk h2 { font-family: 'Source Serif 4', Georgia, serif; font-size: 19px; margin: 0; }
  .talk p { margin: 3px 0 0; font-size: 13.5px; color: var(--ink-2); }
  .sheet-bg { position: fixed; inset: 0; background: rgba(15,36,54,.42); display: none; align-items: flex-end;
    justify-content: center; z-index: 10; }
  .sheet-bg.open { display: flex; }
  .sheet { background: #fff; width: 100%; max-width: 520px; border-radius: 22px 22px 0 0; padding: 22px 20px 28px;
    animation: up .22s ease-out; }
  @media (min-width: 600px) { .sheet-bg { align-items: center; } .sheet { border-radius: 22px; } }
  @keyframes up { from { transform: translateY(30px); opacity: 0; } to { transform: none; opacity: 1; } }
  .sheet h3 { font-family: 'Source Serif 4', Georgia, serif; font-size: 21px; margin: 0 0 4px; }
  .sheet .sub { font-size: 13.5px; color: var(--ink-2); margin: 0 0 16px; }
  .line-item { display: flex; justify-content: space-between; font-size: 14.5px; padding: 10px 0; border-bottom: 1px solid var(--line); }
  .line-item.total { font-weight: 700; border-bottom: none; }
  .demo-note { font-size: 12px; color: var(--amber); background: #fdf6e7; border-radius: 10px; padding: 8px 12px; margin: 12px 0 16px; }
  .done { text-align: center; padding: 6px 0 0; }
  .done .tick { width: 54px; height: 54px; border-radius: 50%; background: var(--green-bg); color: var(--green);
    display: flex; align-items: center; justify-content: center; font-size: 26px; margin: 0 auto 12px; }
  .unlocked { display: none; }
  .is-paid .unlocked { display: block; }
  .is-paid .locked { display: none; }
  .err { color: #a33; font-size: 13px; margin-top: 10px; display: none; }
  .center { min-height: 70vh; display: flex; align-items: center; justify-content: center; text-align: center; }
  @media (prefers-reduced-motion: reduce) { .caret, .sheet { animation: none; } }
</style>
"""


def _page(title: str, body: str, script: str = "") -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
{_STYLE}
</head>
<body>
<div class="wrap">
<div class="top">
  <a class="brand" href="/"><img src="/static/wi-logo.png" alt="" width="26" height="26"> Wi</a>
  <span class="tag">Wi Expert</span>
</div>
{body}
</div>
{script}
</body>
</html>"""


def _answer_html(text: str) -> str:
    """The twin's plain-text answer as paragraphs and bullet lists. Lines
    starting with "- " become list items; everything is escaped."""
    blocks = []
    for block in text.strip().split("\n\n"):
        lines = [line.strip() for line in block.split("\n") if line.strip()]
        if lines and all(line.startswith("- ") for line in lines):
            blocks.append("<ul>" + "".join(f"<li>{escape(line[2:])}</li>" for line in lines) + "</ul>")
        elif lines:
            blocks.append("<p>" + "<br>".join(escape(line) for line in lines) + "</p>")
    return "".join(blocks)


def _talk_section(rec: ExpertRecommendation, expert: Expert, paid: bool) -> str:
    """The "talk to them" card and its checkout sheet (mock payment)."""
    first = escape(expert.first_name)
    price = f"${expert.price_usd}"
    return f"""
<div class="card{' is-paid' if paid else ''}" id="talk">
  <div class="talk">
    <img class="avatar sm" src="{escape(avatar_url(expert))}" alt="">
    <div>
      <h2 class="locked">Talk to {first} directly</h2>
      <h2 class="unlocked">You're connected with {first}</h2>
      <p class="locked">{escape(price)} for a {escape(expert.price_unit)}. Usually replies within a few hours.</p>
      <p class="unlocked">Message {first} on WhatsApp to set up your {escape(expert.price_unit)}.</p>
    </div>
  </div>
  <div class="actions">
    <button class="btn btn-primary locked" type="button" data-open-sheet>Talk to {first} &middot; {escape(price)}</button>
    <a class="btn btn-green unlocked" data-chat href="{escape(chat_url(expert, rec.question))}">Message {first} on WhatsApp</a>
  </div>
</div>

<div class="sheet-bg" id="sheet" role="dialog" aria-modal="true" aria-labelledby="sheet-title">
  <div class="sheet">
    <div id="checkout">
      <h3 id="sheet-title">Book {escape(expert.name)}</h3>
      <p class="sub">{escape(expert.title)}</p>
      <div class="line-item"><span>{escape(expert.price_unit[0].upper() + expert.price_unit[1:])}</span><span>{escape(price)}</span></div>
      <div class="line-item"><span>Wi service fee</span><span>$0</span></div>
      <div class="line-item total"><span>Total</span><span>{escape(price)}</span></div>
      <div class="demo-note">Demo checkout: you won't be charged.</div>
      <div class="actions" style="margin-top:0">
        <button class="btn btn-primary" type="button" id="pay">Pay {escape(price)}</button>
        <button class="btn btn-ghost" type="button" data-close-sheet>Not now</button>
      </div>
      <div class="err" id="pay-err">Something went wrong. Please try again.</div>
    </div>
    <div id="paid" class="done" hidden>
      <div class="tick">&#10003;</div>
      <h3>You're booked with {first}</h3>
      <p class="sub">Send {first} a message to pick a time. Your question is already filled in.</p>
      <div class="actions">
        <a class="btn btn-green" data-chat href="{escape(chat_url(expert, rec.question))}">Message {first} on WhatsApp</a>
        <button class="btn btn-ghost" type="button" data-close-sheet>Done</button>
      </div>
    </div>
  </div>
</div>"""


_TALK_SCRIPT = """
<script>
(function () {
  var sheet = document.getElementById('sheet');
  var talk = document.getElementById('talk');
  document.querySelectorAll('[data-open-sheet]').forEach(function (b) {
    b.addEventListener('click', function () { sheet.classList.add('open'); });
  });
  document.querySelectorAll('[data-close-sheet]').forEach(function (b) {
    b.addEventListener('click', function () { sheet.classList.remove('open'); });
  });
  sheet.addEventListener('click', function (e) { if (e.target === sheet) sheet.classList.remove('open'); });
  var pay = document.getElementById('pay');
  pay.addEventListener('click', function () {
    pay.disabled = true; pay.textContent = 'Processing\\u2026';
    document.getElementById('pay-err').style.display = 'none';
    fetch(window.location.pathname.replace(/\\/answer$/, '') + '/pay', { method: 'POST' })
      .then(function (r) { if (!r.ok) throw new Error(); return r.json(); })
      .then(function (data) {
        document.querySelectorAll('[data-chat]').forEach(function (a) { a.href = data.chat_url; });
        document.getElementById('checkout').hidden = true;
        document.getElementById('paid').hidden = false;
        talk.classList.add('is-paid');
      })
      .catch(function () {
        pay.disabled = false; pay.textContent = pay.dataset.label;
        document.getElementById('pay-err').style.display = 'block';
      });
  });
  pay.dataset.label = pay.textContent;
})();
</script>
"""


def render_profile(rec: ExpertRecommendation, expert: Expert) -> str:
    first = escape(expert.first_name)
    reason = rec.reason or f"{expert.title} with {expert.years} years of experience in exactly this."
    body = f"""
<div class="card">
  <div class="hero">
    <img class="avatar" src="{escape(avatar_url(expert))}" alt="">
    <div>
      <h1>{escape(expert.name)}</h1>
      <div class="title">{escape(expert.title)}</div>
      <div class="meta"><span class="stars">&#9733; {expert.rating}</span><span>{expert.reviews} reviews</span><span>{escape(expert.location)}</span></div>
    </div>
  </div>
  <div class="stats">
    <div class="stat"><b>{expert.years} yrs</b><span>experience</span></div>
    <div class="stat"><b>{expert.sessions:,}</b><span>people helped</span></div>
    <div class="stat"><b>${expert.price_usd}</b><span>{escape(expert.price_unit)}</span></div>
  </div>
  <div class="why">
    <div class="why-label">Why Wi recommends {first}</div>
    <p>{escape(reason)}</p>
  </div>
  <div class="actions">
    <a class="btn btn-primary" href="/expert/{escape(rec.token)}/answer">See {first}'s answer to your question &rarr;</a>
  </div>
</div>

<div class="card">
  <p class="section-label">About</p>
  <p class="bio">{escape(expert.bio)}</p>
</div>

<div class="card">
  <p class="section-label">Credentials</p>
  <ul class="creds">{''.join(f'<li>{escape(c)}</li>' for c in expert.credentials)}</ul>
</div>

<div class="card">
  <p class="section-label">Specialties</p>
  <div class="chips">{''.join(f'<span class="chip">{escape(s)}</span>' for s in expert.specialties)}</div>
</div>
{_talk_section(rec, expert, rec.paid_at is not None)}
"""
    return _page(f"{expert.name} on Wi", body, _TALK_SCRIPT)


_TYPE_SCRIPT = """
<script>
(function () {
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  var root = document.getElementById('answer');
  var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  var nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  var texts = nodes.map(function (n) { return n.nodeValue; });
  nodes.forEach(function (n) { n.nodeValue = ''; });
  var blocks = Array.prototype.slice.call(root.querySelectorAll('p, li'));
  blocks.forEach(function (b) { b.style.display = 'none'; });
  var caret = document.createElement('span'); caret.className = 'caret';
  var after = document.getElementById('after-answer'); after.style.visibility = 'hidden';
  var i = 0, words = [], node = null;
  function show(n) {
    var el = n.parentNode;
    while (el && el !== root) { if (el.style && el.style.display === 'none') el.style.display = ''; el = el.parentNode; }
    el = n.parentNode; el.appendChild(caret);
  }
  function step() {
    if (!words.length) {
      if (i >= nodes.length) { caret.remove(); after.style.visibility = ''; return; }
      node = nodes[i]; words = texts[i].split(/(\\s+)/); i++; show(node);
    }
    var chunk = words.splice(0, 3).join('');
    node.nodeValue += chunk;
    node.parentNode.appendChild(caret);
    setTimeout(step, 28);
  }
  setTimeout(step, 650);
})();
</script>
"""


def render_answer(rec: ExpertRecommendation, expert: Expert, answer: str) -> str:
    first = escape(expert.first_name)
    body = f"""
<a class="back" href="/expert/{escape(rec.token)}">&larr; {escape(expert.name)}'s profile</a>
<div class="ask"><div class="ask-bubble">{escape(rec.question)}</div></div>
<div class="card">
  <div class="twin-head">
    <img class="avatar sm" src="{escape(avatar_url(expert))}" alt="">
    <div>
      <div class="twin-name">{escape(expert.name)}</div>
      <div class="twin-badge">&#10022; Digital twin</div>
    </div>
  </div>
  <div class="answer" id="answer">{_answer_html(answer)}</div>
  <div class="disclaimer">Answered by {first}'s digital twin, an AI built from {first}'s own advice. It isn't {first} personally, and it isn't professional advice for your situation.</div>
</div>
<div id="after-answer">
{_talk_section(rec, expert, rec.paid_at is not None)}
</div>
"""
    return _page(f"{expert.name}'s answer", body, _TYPE_SCRIPT + _TALK_SCRIPT)


def render_not_found() -> str:
    body = """
<div class="center"><div>
  <h1>This link has expired</h1>
  <p class="bio" style="margin-top:8px">Expert links last 24 hours. Ask Wi your question again on WhatsApp for a fresh one.</p>
</div></div>"""
    return _page("Link expired", body)
