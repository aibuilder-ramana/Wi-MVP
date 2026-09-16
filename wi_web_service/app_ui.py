"""The signed-in app pages: /login (phone+OTP), /settings, /workspace -
reproduces the mockup's exact visual design (Poppins, #dcdcd4 background,
white rounded cards) faithfully, wired to the real JSON API in api/settings.py
and api/workspace.py instead of the mockup's placeholder state.

/login is plain two-step server-rendered forms (no JS), matching ui.py's
existing onboarding-flow style - no mockup was given for this screen, so it
follows the pattern already established here rather than inventing a new one.
/settings and /workspace are real client-side pages (vanilla JS, no
framework, no build step - same "no build step" rule ui.py's own docstring
states) since the mockup's interactions (an async Save, a connector toggle
that updates in place, a sliding drawer) need it to feel right.
"""
from html import escape

_APP_HEAD = """
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0; min-height: 100vh; background: #dcdcd4; font-family: 'Poppins', system-ui, sans-serif;
    display: flex; align-items: center; justify-content: center; padding: 24px;
  }
  a { color: #5b8f13; text-decoration: none; }
  a:hover { color: #4a7610; }
  .phone {
    width: 100%; max-width: 440px; background: #fff; border-radius: 26px; overflow: hidden;
    box-shadow: 0 22px 50px rgba(15,36,54,.14); display: flex; flex-direction: column; min-height: 70vh;
  }
  .topbar {
    flex: none; display: flex; align-items: center; gap: 18px; padding: 18px 20px;
    border-bottom: 1px solid rgba(15,36,54,.09);
  }
  .hamburger { flex: none; background: none; border: none; padding: 4px; cursor: pointer;
    display: flex; flex-direction: column; gap: 4px; width: 30px; }
  .hamburger span { display: block; height: 2px; border-radius: 2px; background: #0f2436; }
  .topbar h1 { font-size: 19px; font-weight: 700; color: #0f2436; letter-spacing: -.3px; margin: 0; }
  .content { flex: 1; overflow-y: auto; padding: 22px 20px 34px; display: flex; flex-direction: column; gap: 26px; }
  .section { display: flex; flex-direction: column; gap: 6px; }
  .section-title { font-size: 15px; font-weight: 700; color: #0f2436; }
  .section-hint { font-size: 13.5px; line-height: 1.4; color: #8a949c; }
  .box { margin-top: 8px; border: 1px solid rgba(15,36,54,.1); border-radius: 18px; padding: 14px; }
  .box.rows { padding: 0; overflow: hidden; }
  .row { display: flex; align-items: center; gap: 14px; padding: 15px 16px; }
  .row + .row { border-top: 1px solid rgba(15,36,54,.08); }
  .row-icon { flex: none; width: 26px; height: 26px; border: 1.8px solid #8a949c; border-radius: 6px;
    display: flex; align-items: center; justify-content: center; font-size: 14px; color: #8a949c; }
  .row-label { display: block; font-size: 15px; font-weight: 700; color: #0f2436; }
  .row-sub { display: block; font-size: 13.5px; color: #8a949c; margin-top: 2px; }
  input[type=text], input[type=email], input[type=tel] {
    width: 100%; box-sizing: border-box; background: #fff; border: 1px solid rgba(15,36,54,.14);
    border-radius: 12px; padding: 13px 14px; font-family: inherit; font-size: 16px; color: #0f2436; outline: none;
  }
  .btn {
    background: #f3f4f2; border: none; border-radius: 11px; padding: 10px 16px;
    font-family: inherit; font-size: 14px; font-weight: 700; color: #0f2436; cursor: pointer;
  }
  .btn-primary { background: #0f2436; color: #fff; border-radius: 12px; padding: 11px 22px; font-size: 14.5px; }
  .save-row { display: flex; align-items: center; justify-content: flex-end; gap: 12px; margin-top: 12px; }
  .save-note { font-size: 12.5px; color: #5b8f13; }
  .connector { border: 1px solid rgba(15,36,54,.1); border-radius: 18px; padding: 16px; display: flex; align-items: flex-start; gap: 13px; }
  .connector-tile { flex: none; width: 36px; height: 36px; border-radius: 10px; background: #eaf3ff; color: #1a73e8;
    display: flex; align-items: center; justify-content: center; font-size: 15px; font-weight: 800; }
  .channels { display: flex; gap: 12px; }
  .channel-btn { flex: 1; display: flex; align-items: center; justify-content: center; gap: 10px;
    border-radius: 26px; padding: 15px 8px; font-family: inherit; font-size: 15.5px; font-weight: 700;
    color: #0f2436; cursor: pointer; background: #f3f4f2; border: 1px solid transparent; }
  .channel-btn.active { background: #eef7ee; border-color: #5b8f13; }
  .drawer-overlay { position: fixed; inset: 0; z-index: 5; background: rgba(15,36,54,.34);
    display: none; align-items: stretch; }
  .drawer-overlay.open { display: flex; }
  .drawer { width: 74%; max-width: 280px; background: #fff; box-shadow: 12px 0 40px rgba(15,36,54,.2);
    padding: 22px 16px; display: flex; flex-direction: column; gap: 6px; }
  .drawer a { display: block; border-radius: 13px; padding: 13px 14px; font-size: 15.5px; font-weight: 600; color: #0f2436; }
  .drawer a.active { background: #eef7ee; }
  .center-page { min-height: 60vh; display: flex; align-items: center; justify-content: center; color: #8a949c; }
  .error { color: #a33; font-size: 13px; }
</style>
"""


def _app_page(title: str, body: str, script: str = "") -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
{_APP_HEAD}
</head>
<body>
{body}
<script>{script}</script>
</body>
</html>"""


def _drawer(active: str) -> str:
    settings_class = ' class="active"' if active == "settings" else ""
    workspace_class = ' class="active"' if active == "workspace" else ""
    settings_link = f'<a{settings_class} href="/settings">Settings</a>'
    workspace_link = f'<a{workspace_class} href="/workspace">Workspace</a>'
    return f"""
<div class="drawer-overlay" id="drawer">
  <div class="drawer">
    {workspace_link}
    {settings_link}
    <a href="#" onclick="fetch('/auth/logout',{{method:'POST'}}).then(()=>location.href='/login')">Log out</a>
  </div>
  <div style="flex:1" onclick="document.getElementById('drawer').classList.remove('open')"></div>
</div>
"""


_DRAWER_SCRIPT = """
function toggleDrawer(){document.getElementById('drawer').classList.toggle('open');}
"""


def render_login_phone_page(error: str = "") -> str:
    error_html = f'<p class="error">{escape(error)}</p>' if error else ""
    body = f"""
<div class="phone">
  <div class="content" style="justify-content:center;text-align:center">
    <h1 style="font-size:22px;color:#0f2436;margin:0 0 8px">Sign in to Wi</h1>
    <p class="section-hint">Enter your phone number and we'll text you a code.</p>
    {error_html}
    <form method="post" action="/login/request-code" style="display:flex;flex-direction:column;gap:12px;margin-top:8px">
      <input type="tel" name="phone_number" placeholder="+14155551234" required autofocus>
      <button class="btn btn-primary" type="submit">Send code</button>
    </form>
  </div>
</div>
"""
    return _app_page("Sign in", body)


def render_login_code_page(phone_number: str, error: str = "") -> str:
    safe_phone = escape(phone_number)
    error_html = f'<p class="error">{escape(error)}</p>' if error else ""
    body = f"""
<div class="phone">
  <div class="content" style="justify-content:center;text-align:center">
    <h1 style="font-size:22px;color:#0f2436;margin:0 0 8px">Enter your code</h1>
    <p class="section-hint">We sent a 6-digit code to {safe_phone}.</p>
    {error_html}
    <form method="post" action="/login/verify-code" style="display:flex;flex-direction:column;gap:12px;margin-top:8px">
      <input type="hidden" name="phone_number" value="{safe_phone}">
      <input type="text" name="code" placeholder="123456" inputmode="numeric" maxlength="6" required autofocus>
      <button class="btn btn-primary" type="submit">Verify and sign in</button>
    </form>
    <form method="post" action="/login/request-code" style="margin-top:4px">
      <input type="hidden" name="phone_number" value="{safe_phone}">
      <button class="btn" type="submit" style="width:100%">Resend code</button>
    </form>
  </div>
</div>
"""
    return _app_page("Enter code", body)


def render_settings_page() -> str:
    body = f"""
<div class="phone">
  <div class="topbar">
    <button class="hamburger" onclick="toggleDrawer()"><span></span><span></span><span></span></button>
    <h1>Settings</h1>
  </div>
  <div class="content" id="content">
    <div class="center-page">Loading&hellip;</div>
  </div>
</div>
{_drawer("settings")}
"""
    script = _DRAWER_SCRIPT + r"""
async function loadMe() {
  const res = await fetch('/api/me', {credentials: 'include'});
  if (res.status === 401) { location.href = '/login'; return; }
  const me = await res.json();
  render(me);
}

function render(me) {
  const el = document.getElementById('content');
  el.innerHTML = `
    <div class="section">
      <span class="section-title">Name</span>
      <span class="section-hint">The display name Wi uses when it writes to you and on your behalf</span>
      <div class="box">
        <input type="text" id="nameInput" value="${me.name ? escapeHtml(me.name) : ''}">
        <div class="save-row">
          <span class="save-note" id="nameNote"></span>
          <button class="btn" onclick="saveName()">Save</button>
        </div>
      </div>
    </div>

    <div class="section">
      <span class="section-title">Sign-in methods</span>
      <span class="section-hint">The phone number you use to sign in, and the iCloud email linked to your texts</span>
      <div class="box rows">
        <div class="row">
          <span class="row-icon">&#9743;</span>
          <span style="flex:1;min-width:0">
            <span class="row-label">Phone</span>
            <span class="row-sub">${me.phone_number ? escapeHtml(me.phone_number) : 'Not set'}</span>
          </span>
        </div>
        <div class="row">
          <span class="row-icon">@</span>
          <span style="flex:1;min-width:0">
            <span class="row-label">iCloud email for iMessage</span>
            <span class="row-sub">${me.icloud_email ? escapeHtml(me.icloud_email) : 'For texting from an iCloud address'}</span>
          </span>
          <button class="btn" onclick="linkIcloud()">${me.icloud_email ? 'Change' : 'Link'}</button>
        </div>
      </div>
    </div>

    <div class="section">
      <span class="section-title">WhatsApp</span>
      <span class="section-hint">The number you use to message Wi on WhatsApp. This does not change your sign-in number or add a sign-in method.</span>
      <div class="box" style="display:flex;align-items:center;gap:14px">
        <span style="flex:1;min-width:0" id="waDisplay">${me.whatsapp_number ? escapeHtml(me.whatsapp_number) : 'Not set'}</span>
        <button class="btn" onclick="editWhatsapp()">${me.whatsapp_number ? 'Change' : 'Add'}</button>
      </div>
    </div>
  `;
}

function escapeHtml(s) {
  const d = document.createElement('div'); d.innerText = s; return d.innerHTML;
}

async function saveName() {
  const name = document.getElementById('nameInput').value;
  const res = await fetch('/api/me', {
    method: 'PATCH', credentials: 'include',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({name}),
  });
  const note = document.getElementById('nameNote');
  note.textContent = res.ok ? 'Saved' : 'Could not save';
  setTimeout(() => { note.textContent = ''; }, 2000);
}

async function linkIcloud() {
  const email = prompt('iCloud email address:');
  if (!email) return;
  const res = await fetch('/api/me/icloud-email', {
    method: 'POST', credentials: 'include',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({email}),
  });
  if (res.ok) loadMe(); else alert('Could not link that email');
}

async function editWhatsapp() {
  const number = prompt('WhatsApp number (e.g. +14155551234):');
  if (!number) return;
  const res = await fetch('/api/me/whatsapp-number', {
    method: 'PATCH', credentials: 'include',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({whatsapp_number: number}),
  });
  if (res.ok) loadMe(); else alert('Could not save that number');
}

loadMe();
"""
    return _app_page("Settings", body, script)


def render_workspace_page() -> str:
    body = f"""
<div class="phone">
  <div class="topbar">
    <button class="hamburger" onclick="toggleDrawer()"><span></span><span></span><span></span></button>
    <h1>Workspace</h1>
  </div>
  <div class="content" id="content">
    <div class="center-page">Loading&hellip;</div>
  </div>
</div>
{_drawer("workspace")}
"""
    script = _DRAWER_SCRIPT + r"""
async function loadWorkspace() {
  const res = await fetch('/api/workspace', {credentials: 'include'});
  if (res.status === 401) { location.href = '/login'; return; }
  const ws = await res.json();
  render(ws);
}

function connectorRow(c) {
  const label = c.connected ? 'Disconnect' : 'Connect';
  const action = c.connected ? `disconnectConnector('${c.key}')` : `location.href='/auth/google/login'`;
  const desc = c.connected ? `Connected as ${escapeHtml(c.google_email || '')}` : 'Not connected';
  return `
    <div class="connector">
      <span class="connector-tile">${c.name[0]}</span>
      <span style="flex:1;min-width:0">
        <span class="row-label">${escapeHtml(c.name)}</span>
        <span class="row-sub">${desc}</span>
      </span>
      <button class="btn" onclick="${action}">${label}</button>
    </div>`;
}

function render(ws) {
  const el = document.getElementById('content');
  el.innerHTML = `
    <div style="display:flex;flex-direction:column;align-items:center;gap:10px">
      <span style="font-size:13px;color:#8a949c;text-align:center;max-width:270px">Everything Wi can reach on your behalf, in one place.</span>
    </div>
    <div class="section">
      <span class="section-title">Contact</span>
      <div class="channels">
        <button class="channel-btn ${ws.reply_channel === 'messages' ? 'active' : ''}" onclick="setChannel('messages')">Messages</button>
        <button class="channel-btn ${ws.reply_channel === 'whatsapp' ? 'active' : ''}" onclick="setChannel('whatsapp')">WhatsApp</button>
      </div>
    </div>
    <div class="section">
      <div style="display:flex;align-items:center;gap:8px">
        <span class="section-title">Connectors</span>
        <span style="flex:1"></span>
        <span style="font-size:13px;color:#8a949c">${ws.connected_count} connected</span>
      </div>
      ${ws.connectors.map(connectorRow).join('')}
    </div>
  `;
}

function escapeHtml(s) {
  const d = document.createElement('div'); d.innerText = s || ''; return d.innerHTML;
}

async function setChannel(channel) {
  const res = await fetch('/api/workspace/contact-channel', {
    method: 'PATCH', credentials: 'include',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({reply_channel: channel}),
  });
  if (res.ok) render(await res.json());
}

async function disconnectConnector(key) {
  if (!confirm('Disconnect this connector?')) return;
  const res = await fetch(`/api/connectors/${key}/disconnect`, {method: 'POST', credentials: 'include'});
  if (res.ok) render(await res.json()); else alert('Could not disconnect');
}

loadWorkspace();
"""
    return _app_page("Workspace", body, script)
