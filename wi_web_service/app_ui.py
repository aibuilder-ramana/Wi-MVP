"""The app pages: /login (phone+OTP, single-page fetch-driven; / just
redirects here), /settings, /workspace - the latter two are a real
full-width desktop page (sidebar + content, Poppins, off-white background),
wired to the real JSON API in api/settings.py and api/workspace.py.

/login is one page/one URL - phoneStep/codeStep toggle via JS and both
fetch() the real JSON endpoints (/auth/otp/request, /auth/otp/verify)
directly, so the address bar never changes between steps. /settings and
/workspace are real client-side pages (vanilla JS, no framework, no build
step - same "no build step" rule ui.py's own docstring states) since the
mockup's interactions (an async Save, a connector toggle that updates in
place, a sliding drawer) need it to feel right.
"""
from html import escape

_APP_HEAD = """
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700&family=Source+Serif+4:opsz,wght@8..60,600&display=swap" rel="stylesheet">
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0; min-height: 100vh; background: #f7f6f2; font-family: 'Poppins', system-ui, sans-serif;
    display: flex; align-items: flex-start; justify-content: center; padding: 24px;
  }
  a { color: #5b8f13; text-decoration: none; }
  a:hover { color: #4a7610; }
  .phone {
    width: 100%; background: transparent; display: flex; flex-direction: column; position: relative;
  }
  .hamburger {
    position: absolute; top: -6px; left: 0; z-index: 2;
    flex: none; background: none; border: none; padding: 4px; cursor: pointer;
    display: flex; flex-direction: column; gap: 4px; width: 30px;
  }
  .hamburger span { display: block; height: 2px; border-radius: 2px; background: #0f2436; }
  .content { flex: 1; padding: 46px 0 60px; display: flex; flex-direction: column; gap: 34px; }
  .section { display: flex; flex-direction: column; gap: 5px; }
  .section-title { font-size: 15px; font-weight: 600; color: #0f2436; font-family: 'Source Serif 4', Georgia, serif; }
  .section-hint { font-size: 13px; line-height: 1.4; color: #8a949c; }
  .box { margin-top: 8px; border: 1px solid rgba(15,36,54,.1); border-radius: 16px; padding: 13px; }
  .box.rows { padding: 0; overflow: hidden; border: none; border-top: 1.5px solid #14140f; border-radius: 0; }
  .row { display: flex; align-items: center; gap: 13px; padding: 13px 15px; }
  .row + .row { border-top: 1px solid rgba(15,36,54,.08); }
  .row-icon { flex: none; width: 24px; height: 24px; border: 1.6px solid #8a949c; border-radius: 6px;
    display: flex; align-items: center; justify-content: center; font-size: 12.5px; color: #8a949c; }
  .row-icon-whatsapp { border: none; border-radius: 50%; background: #3fbf5e; }
  .row.clickable { cursor: pointer; }
  .chevron { flex: none; color: #c3c9cc; font-size: 18px; }
  .pill { flex: none; font-size: 11px; font-weight: 700; padding: 3px 10px; border-radius: 999px; }
  .pill.ok { background: #eef7ee; color: #5b8f13; }
  .switch { position: relative; display: inline-block; flex: none; width: 42px; height: 24px; }
  .switch input { opacity: 0; width: 0; height: 0; }
  .switch-track { position: absolute; inset: 0; background: #d7dade; border-radius: 999px;
    cursor: pointer; transition: background .15s; }
  .switch-track::before { content: ""; position: absolute; height: 18px; width: 18px; left: 3px; top: 3px;
    background: #fff; border-radius: 50%; transition: transform .15s; box-shadow: 0 1px 2px rgba(0,0,0,.2); }
  .switch input:checked + .switch-track { background: #0f2436; }
  .switch input:checked + .switch-track::before { transform: translateX(18px); }
  .row-label { display: block; font-size: 13.5px; font-weight: 700; color: #0f2436; }
  .row-sub { display: block; font-size: 12px; color: #8a949c; margin-top: 2px; }
  input[type=text], input[type=email], input[type=tel] {
    width: 100%; box-sizing: border-box; background: #fff; border: 1px solid rgba(15,36,54,.14);
    border-radius: 11px; padding: 11px 13px; font-family: inherit; font-size: 14px; color: #0f2436; outline: none;
  }
  .btn {
    background: #f3f4f2; border: none; border-radius: 10px; padding: 9px 14px;
    font-family: inherit; font-size: 12.5px; font-weight: 700; color: #0f2436; cursor: pointer;
    transition: background .12s;
  }
  .btn:hover:not(:disabled) { background: #e7e8e4; }
  .btn-primary {
    background: #0f2436; color: #fff; border-radius: 11px; padding: 10px 20px; font-size: 13px;
    transition: background .12s;
  }
  .btn-primary:hover:not(:disabled) { background: #1c3a55; }
  .btn-danger { background: #e0483e; color: #fff; }
  .btn-danger:hover { background: #c93e35; color: #fff; }
  .connector { border: 1px solid rgba(15,36,54,.1); border-radius: 16px; padding: 15px; display: flex; align-items: flex-start; gap: 12px; }
  .connector-tile { flex: none; width: 32px; height: 32px; border-radius: 9px; background: #eaf3ff; color: #1a73e8;
    display: flex; align-items: center; justify-content: center; font-size: 13px; font-weight: 800; }
  .channels { display: flex; gap: 12px; }
  .channel-btn { flex: 1; display: flex; align-items: center; justify-content: center; gap: 10px;
    border-radius: 24px; padding: 13px 8px; font-family: inherit; font-size: 13.5px; font-weight: 700;
    color: #0f2436; cursor: pointer; background: #f3f4f2; border: 1px solid rgba(15,36,54,.14); }
  .channel-btn.active { background: #eef7ee; border-color: #5b8f13; }
  .channel-btn:not(.active) { color: #6b7178; }
  .channel-btn:not(.active):hover { background: #ebebe7; border-color: rgba(15,36,54,.28); }
  .drawer-overlay { position: fixed; inset: 0; z-index: 5; background: rgba(15,36,54,.34);
    display: none; align-items: stretch; }
  .drawer-overlay.open { display: flex; }
  .drawer { width: 74%; max-width: 280px; background: #fff; box-shadow: 12px 0 40px rgba(15,36,54,.2);
    padding: 22px 16px; display: flex; flex-direction: column; gap: 6px; }
  .drawer a { display: block; border-radius: 12px; padding: 12px 14px; font-size: 13.5px; font-weight: 600; color: #0f2436; }
  .drawer a.active { background: #eef7ee; }
  .center-page { min-height: 60vh; display: flex; align-items: center; justify-content: center; color: #8a949c; }
  .error { color: #a33; font-size: 12px; }
  .app-shell {
    width: 100%; max-width: 1080px; display: flex; gap: 56px; align-items: flex-start;
    justify-content: flex-start; margin-top: 40px; min-height: calc(100vh - 120px);
  }
  .sidebar { display: none; }
  .sidebar-footer { display: none; }
  @media (min-width: 860px) {
    .hamburger { visibility: hidden; }
    .app-shell { align-items: stretch; }
    .sidebar {
      display: flex; flex-direction: column; gap: 2px; width: 210px; flex: none;
      background: transparent; padding-top: 2px;
    }
    .sidebar-brand { font-family: 'Source Serif 4', Georgia, serif; font-size: 26px; font-weight: 600;
      color: #14140f; padding: 0 10px 22px; display: flex; align-items: center; gap: 8px; }
    .sidebar-brand img { display: block; }
    .sidebar a { display: block; border-radius: 8px; padding: 10px 10px; font-size: 17px;
      font-weight: 500; color: #14140f; text-decoration: none; }
    .sidebar a.active { text-decoration: underline; text-underline-offset: 3px; }
    .sidebar a:hover:not(.active) { color: #6b6558; }
    .sidebar-footer {
      display: block; margin-top: auto; padding: 20px 10px 0; font-size: 13px;
      color: #8a8577; line-height: 1.5;
    }
    .sidebar-footer-row { display: flex; align-items: center; gap: 10px; }
    .sidebar-avatar { width: 34px; height: 34px; border-radius: 50%; object-fit: cover; flex: none; }
    .phone { flex: 1; max-width: 760px; }
    .content { padding-top: 4px; }
  }
</style>
"""


def _app_page(title: str, body: str, script: str = "", extra_head: str = "") -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
{_APP_HEAD}
{extra_head}
</head>
<body>
{body}
<script>{script}</script>
</body>
</html>"""


def _sidebar(active: str) -> str:
    """Persistent left nav for wide screens (see the .app-shell/.sidebar
    media query in _APP_HEAD) - same two links as _drawer's mobile overlay,
    just always visible instead of hamburger-triggered. Below the
    860px breakpoint it's display:none and _drawer's hamburger+overlay is
    the only nav, matching how a website's sidebar should behave (always
    there on desktop, collapses on small screens) rather than acting like a
    mobile app on every screen size.
    """
    settings_class = ' class="active"' if active == "settings" else ""
    workspace_class = ' class="active"' if active == "workspace" else ""
    invite_class = ' class="active"' if active == "invite" else ""
    return f"""
<nav class="sidebar">
  <div class="sidebar-brand"><img src="/static/wi-logo.png" alt="Wi" width="26" height="25"></div>
  <a{workspace_class} href="/workspace">Workspace</a>
  <a{invite_class} href="/invite">Invite people</a>
  <a{settings_class} href="/settings">Settings</a>
  <a href="#" onclick="fetch('/auth/logout',{{method:'POST'}}).then(()=>location.href='/login')">Log out</a>
  <div class="sidebar-footer" id="sidebarFooter"></div>
</nav>
"""


def _drawer(active: str) -> str:
    settings_class = ' class="active"' if active == "settings" else ""
    workspace_class = ' class="active"' if active == "workspace" else ""
    invite_class = ' class="active"' if active == "invite" else ""
    settings_link = f'<a{settings_class} href="/settings">Settings</a>'
    workspace_link = f'<a{workspace_class} href="/workspace">Workspace</a>'
    invite_link = f'<a{invite_class} href="/invite">Invite people</a>'
    return f"""
<div class="drawer-overlay" id="drawer">
  <div class="drawer">
    {workspace_link}
    {invite_link}
    {settings_link}
    <a href="#" onclick="fetch('/auth/logout',{{method:'POST'}}).then(()=>location.href='/login')">Log out</a>
  </div>
  <div style="flex:1" onclick="document.getElementById('drawer').classList.remove('open')"></div>
</div>
"""


_DRAWER_SCRIPT = """
function toggleDrawer(){document.getElementById('drawer').classList.toggle('open');}
function renderSidebarFooter(name, phone, avatarUrl) {
  const el = document.getElementById('sidebarFooter');
  if (!el) return;
  const avatar = avatarUrl ? `<img class="sidebar-avatar" src="${avatarUrl}" alt="">` : '';
  el.innerHTML = `<div class="sidebar-footer-row">${avatar}<div>` +
    (name ? `<div>${escapeHtml(name)}</div>` : '') +
    (phone ? `<div>${escapeHtml(phone)}</div>` : '') +
    `</div></div>`;
}
"""


_LOGIN_STYLE = """
<style>
  .login-wrap { width: 100%; max-width: 420px; align-self: center; }
  .login-logo { display: block; margin: 0 0 20px; }
  .login-wrap h1 {
    font-family: 'Source Serif 4', Georgia, serif; font-weight: 600; font-size: 27px;
    color: #14140f; margin: 0 0 8px; line-height: 1.2;
  }
  .login-sub { color: #6b6558; font-size: 13.5px; margin: 0 0 24px; }
  .phone-field {
    display: flex; align-items: center; gap: 10px; border: 1px solid #d8d5ce; border-radius: 11px;
    padding: 12px 15px; background: #fff; margin-bottom: 20px;
  }
  .phone-field input {
    border: none; outline: none; flex: 1; font-family: inherit; font-size: 14px; color: #14140f;
    background: transparent; min-width: 0;
  }
  .cc-picker { position: relative; flex: none; }
  .cc-trigger {
    background: none; border: none; font-family: inherit; font-size: 14px; color: #6b6558; cursor: pointer;
    padding-right: 10px; margin-right: 4px; border-right: 1px solid #e4e1d8;
    display: flex; align-items: center; gap: 5px; white-space: nowrap;
  }
  .cc-caret { font-size: 10px; color: #8a8577; }
  .cc-panel {
    position: absolute; top: calc(100% + 8px); left: -12px; z-index: 20; width: 260px;
    background: #fff; border: 1px solid #d8d5ce; border-radius: 12px;
    box-shadow: 0 14px 34px rgba(20,20,15,.16); overflow: hidden;
  }
  .cc-search {
    width: 100%; box-sizing: border-box; padding: 11px 14px; border: none;
    border-bottom: 1px solid #e4e1d8; font-family: inherit; font-size: 13.5px; outline: none;
  }
  .cc-list { max-height: 216px; overflow-y: auto; }
  .cc-item {
    padding: 9px 14px; font-size: 13px; cursor: pointer; display: flex; align-items: center; gap: 9px;
  }
  .cc-item:hover { background: #f5f3ec; }
  .cc-item .cc-name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #14140f; }
  .cc-item .cc-dial { color: #8a8577; }
  .cc-empty { padding: 14px; font-size: 12.5px; color: #8a8577; text-align: center; }
  .login-legal { color: #8a8577; font-size: 11.5px; line-height: 1.6; margin: 0 0 22px; }
  .login-legal a { color: #6b6558; text-decoration: underline; }
  .btn-dark {
    width: 100%; background: #14140f; color: #fff; border: none; border-radius: 11px;
    padding: 14px 18px; font-family: inherit; font-size: 13.5px; font-weight: 700; cursor: pointer;
    display: flex; align-items: center; justify-content: center; gap: 8px;
  }
  .btn-dark:disabled { opacity: .5; cursor: default; }
  .btn-dark:hover:not(:disabled) { background: #2a2a22; }
  .code-boxes { display: flex; gap: 10px; margin-bottom: 20px; }
  .code-boxes input {
    width: 100%; aspect-ratio: 1; text-align: center; font-size: 19px; font-family: inherit;
    border: 1px solid #d8d5ce; border-radius: 10px; outline: none; color: #14140f;
  }
  .code-boxes input:focus { border-color: #14140f; }
  .login-links { font-size: 12px; color: #8a8577; line-height: 1.8; }
  .login-links a { color: #14140f; font-weight: 600; text-decoration: underline; cursor: pointer; }
  .login-links a.disabled { color: #b8b4a8; font-weight: 400; text-decoration: none; cursor: default; pointer-events: none; }
  .login-error { color: #a33; font-size: 12px; margin: 0 0 16px; }
  #codeStep { display: none; }
</style>
"""


def render_google_consent_page(sources: str) -> str:
    """Wi's own in-context disclosure before Google's consent screen - see
    main.py's /connect/google docstring for why this exists as a separate
    step instead of linking straight to /api/connectors/google/connect.
    """
    from urllib.parse import quote
    continue_url = f"/api/connectors/google/connect?sources={quote(sources)}"
    body = f"""
<div class="login-wrap">
  <img class="login-logo" src="/static/wi-logo.png" alt="Wi" width="56" height="54">
  <h1>Connect Google to Wi</h1>
  <p class="login-sub">Wi will read the email content and calendar events you
  choose to authorize, so it can summarize conversations, prepare meeting
  context, and suggest follow-ups for you. The connector cannot send email,
  create or edit calendar events, or change anything in your Google Account.</p>
  <p class="login-sub">Relevant information may be processed by Wi-managed
  AI models, and by Anthropic or OpenAI when configured, to generate your
  assistance. Wi does not use Google data to train models or for
  advertising.</p>
  <p class="login-sub">Wi stores necessary copies and refreshes your enabled
  connections in the background. You can decline, disconnect Google, or
  request deletion at any time - see our <a href="https://getwi.app/privacy-policy.html" target="_blank" rel="noopener">privacy policy</a> for retention and
  deletion details.</p>
  <div style="display:flex;gap:12px;margin-top:4px">
    <a class="btn-dark" style="flex:1;text-decoration:none;text-align:center" href="{continue_url}">Continue to Google</a>
    <a href="/workspace" style="flex:none;display:flex;align-items:center;padding:0 18px;color:#6b6558;font-size:13.5px">Cancel</a>
  </div>
</div>
"""
    return _app_page("Connect Google", body, extra_head=_LOGIN_STYLE)


def render_google_choose_page() -> str:
    """Reached from /workspace's "Connect" button (see connectorRow's
    demoAvailable branch) instead of going straight to /connect/google -
    the demo option needs its own step since picking it skips OAuth
    entirely (see /api/connectors/google/connect-demo).
    """
    body = f"""
<div class="login-wrap">
  <img class="login-logo" src="/static/wi-logo.png" alt="Wi" width="56" height="54">
  <h1>Connect Google</h1>
  <p class="login-sub">Try Wi instantly with a demo account already loaded with
  sample email and calendar data, or connect your own Google account.</p>
  <p class="login-error" id="chooseError" style="display:none"></p>
  <button class="btn btn-primary" style="width:100%;border:none;cursor:pointer;margin-bottom:12px" id="demoBtn" onclick="chooseDemo()">Use demo account</button>
  <button class="btn" style="width:100%;cursor:pointer" onclick="location.href='/connect/google'">Connect your Google account</button>
  <p class="login-links" style="margin-top:20px;text-align:center"><a href="/workspace">Cancel</a></p>
</div>
"""
    script = r"""
async function chooseDemo() {
  const btn = document.getElementById('demoBtn');
  const err = document.getElementById('chooseError');
  err.style.display = 'none';
  btn.disabled = true;
  btn.textContent = 'Setting up…';
  try {
    const res = await fetch('/api/connectors/google/connect-demo', {method: 'POST', credentials: 'include'});
    if (res.ok) { location.href = '/workspace'; return; }
    const data = await res.json().catch(() => ({}));
    err.textContent = data.detail || 'Could not set up the demo account';
    err.style.display = 'block';
  } finally {
    btn.disabled = false;
    btn.textContent = 'Use demo account';
  }
}
"""
    return _app_page("Connect Google", body, script, extra_head=_LOGIN_STYLE)


def render_login_page() -> str:
    """One page, one URL - phoneStep/codeStep toggle via JS instead of a
    server round-trip per step, and both fetch() the real JSON endpoints
    (/auth/otp/request, /auth/otp/verify) directly rather than posting to
    a dedicated /login/* route, so the address bar never changes and a
    failed/retried step never re-navigates.
    """
    body = f"""
<div class="login-wrap">
  <img class="login-logo" src="/static/wi-logo.png" alt="Wi" width="56" height="54">
  <div id="phoneStep">
    <h1>Sign in to Wi</h1>
    <p class="login-sub">We'll send you a code to sign in.</p>
    <p class="login-error" id="phoneError" style="display:none"></p>
    <div class="phone-field">
      <div class="cc-picker" id="ccPicker">
        <button type="button" class="cc-trigger" id="ccTrigger" onclick="toggleCountryList()">
          <span id="ccTriggerLabel">&#127470;&#127475; +91</span><span class="cc-caret">&#9662;</span>
        </button>
        <div class="cc-panel" id="ccPanel" hidden>
          <input type="text" class="cc-search" id="ccSearch" placeholder="Search country or code" oninput="filterCountries()">
          <div class="cc-list" id="ccList"></div>
        </div>
      </div>
      <input type="tel" id="phoneInput" placeholder="55500 00000" inputmode="numeric" autofocus>
    </div>
    <p class="login-legal">By continuing, you agree to Wi's Terms of Service and Privacy Policy.</p>
    <button class="btn-dark" id="sendBtn" onclick="sendCode()">Send code &rarr;</button>
  </div>

  <div id="codeStep">
    <h1>Enter your code</h1>
    <p class="login-sub">We sent a 6-digit code by SMS to <strong id="codePhoneDisplay"></strong>.</p>
    <p class="login-error" id="codeError" style="display:none"></p>
    <p class="login-sub" id="devCodeHint" style="display:none;color:#5b8f13"></p>
    <div class="code-boxes">
      <input maxlength="1" inputmode="numeric">
      <input maxlength="1" inputmode="numeric">
      <input maxlength="1" inputmode="numeric">
      <input maxlength="1" inputmode="numeric">
      <input maxlength="1" inputmode="numeric">
      <input maxlength="1" inputmode="numeric">
    </div>
    <div class="login-links">
      Didn't get it? <a id="resendLink" onclick="resendCode()">Resend code</a>
      &nbsp;or <a onclick="backToPhone()">change number</a>.
    </div>
  </div>

  <div id="waitlistStep" style="display:none">
    <h1>You're not in yet</h1>
    <p class="login-sub" id="waitlistReason">Wi is invite-only right now.</p>
    <p class="login-error" id="waitlistError" style="display:none"></p>
    <div class="phone-field">
      <input type="email" id="waitlistEmailInput" placeholder="you@example.com">
    </div>
    <button class="btn-dark" id="waitlistBtn" onclick="joinWaitlist()">Join the waitlist</button>
    <p class="login-links">
      <a onclick="backToPhoneFromWaitlist()">Use a different number</a>
    </p>
  </div>
</div>
"""
    script = r"""
let currentPhone = '';
let currentWaitlistPhone = '';
let resendTimer = null;

// [name, ISO 3166-1 alpha-2, E.164 calling code] - the flag is derived from
// the ISO code (two regional-indicator codepoints) rather than stored as an
// emoji literal, so this table is just data, not 195 hand-typed glyphs.
const COUNTRIES = [
  ["Afghanistan","AF","93"],["Albania","AL","355"],["Algeria","DZ","213"],["Andorra","AD","376"],
  ["Angola","AO","244"],["Argentina","AR","54"],["Armenia","AM","374"],["Australia","AU","61"],
  ["Austria","AT","43"],["Azerbaijan","AZ","994"],["Bahamas","BS","1"],["Bahrain","BH","973"],
  ["Bangladesh","BD","880"],["Barbados","BB","1"],["Belarus","BY","375"],["Belgium","BE","32"],
  ["Belize","BZ","501"],["Benin","BJ","229"],["Bhutan","BT","975"],["Bolivia","BO","591"],
  ["Bosnia and Herzegovina","BA","387"],["Botswana","BW","267"],["Brazil","BR","55"],
  ["Brunei","BN","673"],["Bulgaria","BG","359"],["Burkina Faso","BF","226"],["Burundi","BI","257"],
  ["Cambodia","KH","855"],["Cameroon","CM","237"],["Canada","CA","1"],["Cape Verde","CV","238"],
  ["Central African Republic","CF","236"],["Chad","TD","235"],["Chile","CL","56"],["China","CN","86"],
  ["Colombia","CO","57"],["Comoros","KM","269"],["Congo (DRC)","CD","243"],["Congo (Republic)","CG","242"],
  ["Costa Rica","CR","506"],["Croatia","HR","385"],["Cuba","CU","53"],["Cyprus","CY","357"],
  ["Czechia","CZ","420"],["Denmark","DK","45"],["Djibouti","DJ","253"],["Dominica","DM","1"],
  ["Dominican Republic","DO","1"],["Ecuador","EC","593"],["Egypt","EG","20"],["El Salvador","SV","503"],
  ["Equatorial Guinea","GQ","240"],["Eritrea","ER","291"],["Estonia","EE","372"],["Eswatini","SZ","268"],
  ["Ethiopia","ET","251"],["Fiji","FJ","679"],["Finland","FI","358"],["France","FR","33"],
  ["Gabon","GA","241"],["Gambia","GM","220"],["Georgia","GE","995"],["Germany","DE","49"],
  ["Ghana","GH","233"],["Greece","GR","30"],["Grenada","GD","1"],["Guatemala","GT","502"],
  ["Guinea","GN","224"],["Guinea-Bissau","GW","245"],["Guyana","GY","592"],["Haiti","HT","509"],
  ["Honduras","HN","504"],["Hong Kong","HK","852"],["Hungary","HU","36"],["Iceland","IS","354"],
  ["India","IN","91"],["Indonesia","ID","62"],["Iran","IR","98"],["Iraq","IQ","964"],
  ["Ireland","IE","353"],["Israel","IL","972"],["Italy","IT","39"],["Ivory Coast","CI","225"],
  ["Jamaica","JM","1"],["Japan","JP","81"],["Jordan","JO","962"],["Kazakhstan","KZ","7"],
  ["Kenya","KE","254"],["Kiribati","KI","686"],["Kosovo","XK","383"],["Kuwait","KW","965"],
  ["Kyrgyzstan","KG","996"],["Laos","LA","856"],["Latvia","LV","371"],["Lebanon","LB","961"],
  ["Lesotho","LS","266"],["Liberia","LR","231"],["Libya","LY","218"],["Liechtenstein","LI","423"],
  ["Lithuania","LT","370"],["Luxembourg","LU","352"],["Macau","MO","853"],["Madagascar","MG","261"],
  ["Malawi","MW","265"],["Malaysia","MY","60"],["Maldives","MV","960"],["Mali","ML","223"],
  ["Malta","MT","356"],["Marshall Islands","MH","692"],["Mauritania","MR","222"],["Mauritius","MU","230"],
  ["Mexico","MX","52"],["Micronesia","FM","691"],["Moldova","MD","373"],["Monaco","MC","377"],
  ["Mongolia","MN","976"],["Montenegro","ME","382"],["Morocco","MA","212"],["Mozambique","MZ","258"],
  ["Myanmar","MM","95"],["Namibia","NA","264"],["Nauru","NR","674"],["Nepal","NP","977"],
  ["Netherlands","NL","31"],["New Zealand","NZ","64"],["Nicaragua","NI","505"],["Niger","NE","227"],
  ["Nigeria","NG","234"],["North Korea","KP","850"],["North Macedonia","MK","389"],["Norway","NO","47"],
  ["Oman","OM","968"],["Pakistan","PK","92"],["Palau","PW","680"],["Palestine","PS","970"],
  ["Panama","PA","507"],["Papua New Guinea","PG","675"],["Paraguay","PY","595"],["Peru","PE","51"],
  ["Philippines","PH","63"],["Poland","PL","48"],["Portugal","PT","351"],["Puerto Rico","PR","1"],
  ["Qatar","QA","974"],["Romania","RO","40"],["Russia","RU","7"],["Rwanda","RW","250"],
  ["Saint Kitts and Nevis","KN","1"],["Saint Lucia","LC","1"],
  ["Saint Vincent and the Grenadines","VC","1"],["Samoa","WS","685"],["San Marino","SM","378"],
  ["Sao Tome and Principe","ST","239"],["Saudi Arabia","SA","966"],["Senegal","SN","221"],
  ["Serbia","RS","381"],["Seychelles","SC","248"],["Sierra Leone","SL","232"],["Singapore","SG","65"],
  ["Slovakia","SK","421"],["Slovenia","SI","386"],["Solomon Islands","SB","677"],["Somalia","SO","252"],
  ["South Africa","ZA","27"],["South Korea","KR","82"],["South Sudan","SS","211"],["Spain","ES","34"],
  ["Sri Lanka","LK","94"],["Sudan","SD","249"],["Suriname","SR","597"],["Sweden","SE","46"],
  ["Switzerland","CH","41"],["Syria","SY","963"],["Taiwan","TW","886"],["Tajikistan","TJ","992"],
  ["Tanzania","TZ","255"],["Thailand","TH","66"],["Timor-Leste","TL","670"],["Togo","TG","228"],
  ["Tonga","TO","676"],["Trinidad and Tobago","TT","1"],["Tunisia","TN","216"],["Turkey","TR","90"],
  ["Turkmenistan","TM","993"],["Tuvalu","TV","688"],["Uganda","UG","256"],["Ukraine","UA","380"],
  ["United Arab Emirates","AE","971"],["United Kingdom","GB","44"],["United States","US","1"],
  ["Uruguay","UY","598"],["Uzbekistan","UZ","998"],["Vanuatu","VU","678"],["Vatican City","VA","39"],
  ["Venezuela","VE","58"],["Vietnam","VN","84"],["Yemen","YE","967"],["Zambia","ZM","260"],
  ["Zimbabwe","ZW","263"],
];

function flagEmoji(iso2) {
  return String.fromCodePoint(...[...iso2.toUpperCase()].map(c => 0x1F1E6 + c.charCodeAt(0) - 65));
}

let selectedDial = '91';

function renderCountryList(filter) {
  const list = document.getElementById('ccList');
  const q = (filter || '').trim().toLowerCase();
  const matches = COUNTRIES.filter(([name, iso2, dial]) =>
    name.toLowerCase().includes(q) || dial.includes(q)
  );
  if (!matches.length) { list.innerHTML = '<div class="cc-empty">No matches</div>'; return; }
  list.innerHTML = matches.map(([name, iso2, dial]) => `
    <div class="cc-item" onclick="selectCountry('${dial}','${iso2}')">
      <span>${flagEmoji(iso2)}</span>
      <span class="cc-name">${name}</span>
      <span class="cc-dial">+${dial}</span>
    </div>`).join('');
}

function selectCountry(dial, iso2) {
  selectedDial = dial;
  document.getElementById('ccTriggerLabel').textContent = `${flagEmoji(iso2)} +${dial}`;
  closeCountryList();
  document.getElementById('phoneInput').focus();
}

function openCountryList() {
  document.getElementById('ccPanel').hidden = false;
  const search = document.getElementById('ccSearch');
  search.value = '';
  renderCountryList('');
  search.focus();
}

function closeCountryList() {
  document.getElementById('ccPanel').hidden = true;
}

function toggleCountryList() {
  document.getElementById('ccPanel').hidden ? openCountryList() : closeCountryList();
}

function filterCountries() {
  renderCountryList(document.getElementById('ccSearch').value);
}

document.addEventListener('click', (e) => {
  if (!document.getElementById('ccPicker').contains(e.target)) closeCountryList();
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') closeCountryList();
});

function fullPhone() {
  const digits = document.getElementById('phoneInput').value.replace(/\D/g, '');
  return '+' + selectedDial + digits;
}

function setError(id, message) {
  const el = document.getElementById(id);
  el.textContent = message;
  el.style.display = message ? 'block' : 'none';
}

function inviteCodeFromUrl() {
  return new URLSearchParams(location.search).get('invite') || null;
}

function escapeHtmlLogin(s) {
  const d = document.createElement('div'); d.innerText = s || ''; return d.innerHTML;
}

function showWaitlist(phone, reason) {
  currentWaitlistPhone = phone;
  document.getElementById('phoneStep').style.display = 'none';
  document.getElementById('waitlistStep').style.display = 'block';
  document.getElementById('waitlistReason').textContent = reason || "Wi is invite-only right now.";
}

function backToPhoneFromWaitlist() {
  document.getElementById('waitlistStep').style.display = 'none';
  document.getElementById('phoneStep').style.display = 'block';
}

async function joinWaitlist() {
  const email = document.getElementById('waitlistEmailInput').value.trim();
  const btn = document.getElementById('waitlistBtn');
  setError('waitlistError', '');
  if (!email) { setError('waitlistError', 'Please enter your email.'); return; }
  btn.disabled = true;
  try {
    const res = await fetch('/waitlist', {
      method: 'POST', credentials: 'include',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({phone_number: currentWaitlistPhone, email}),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) { setError('waitlistError', data.detail || 'Could not join the waitlist - try again shortly'); return; }
    document.getElementById('waitlistStep').innerHTML = `
      <h1>You're on the list</h1>
      <p class="login-sub">We'll email you at ${escapeHtmlLogin(email)} as soon as you're invited.</p>
    `;
  } finally {
    btn.disabled = false;
  }
}

async function sendCode() {
  const phone = fullPhone();
  const btn = document.getElementById('sendBtn');
  setError('phoneError', '');
  btn.disabled = true;
  try {
    const res = await fetch('/auth/otp/request', {
      method: 'POST', credentials: 'include',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({phone_number: phone, invite_code: inviteCodeFromUrl()}),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      if (res.status === 403) { showWaitlist(phone, data.detail); return; }
      setError('phoneError', data.detail || 'Could not send the code');
      return;
    }
    currentPhone = phone;
    document.getElementById('codePhoneDisplay').textContent = phone;
    document.getElementById('phoneStep').style.display = 'none';
    document.getElementById('codeStep').style.display = 'block';
    const boxes = document.querySelectorAll('.code-boxes input');
    boxes.forEach(b => b.value = '');
    showDevCode(data.dev_code);
    boxes[0].focus();
    startResendTimer();
  } finally {
    btn.disabled = false;
  }
}

function showDevCode(devCode) {
  // Twilio isn't configured yet - the backend hands the code straight
  // back instead of texting it. Auto-fill it so testing the real login
  // flow doesn't require reading server logs. Disappears the instant
  // real Twilio credentials are set, since the field stops being sent.
  const hint = document.getElementById('devCodeHint');
  if (!devCode) { hint.style.display = 'none'; return; }
  hint.textContent = `Dev mode (no Twilio configured yet): your code is ${devCode}`;
  hint.style.display = 'block';
  const boxes = document.querySelectorAll('.code-boxes input');
  devCode.split('').forEach((digit, i) => { if (boxes[i]) boxes[i].value = digit; });
  verifyCode(devCode);
}

function startResendTimer() {
  let seconds = 30;
  const link = document.getElementById('resendLink');
  link.classList.add('disabled');
  clearInterval(resendTimer);
  const tick = () => {
    if (seconds <= 0) {
      link.textContent = 'Resend code';
      link.classList.remove('disabled');
      clearInterval(resendTimer);
      return;
    }
    link.textContent = `Resend code in ${seconds}s`;
    seconds -= 1;
  };
  tick();
  resendTimer = setInterval(tick, 1000);
}

async function resendCode() {
  if (document.getElementById('resendLink').classList.contains('disabled')) return;
  const res = await fetch('/auth/otp/request', {
    method: 'POST', credentials: 'include',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({phone_number: currentPhone, invite_code: inviteCodeFromUrl()}),
  });
  const data = await res.json().catch(() => ({}));
  if (res.ok) { showDevCode(data.dev_code); startResendTimer(); }
}

function backToPhone() {
  clearInterval(resendTimer);
  document.getElementById('codeStep').style.display = 'none';
  document.getElementById('phoneStep').style.display = 'block';
  document.getElementById('phoneInput').focus();
}

async function verifyCode(code) {
  setError('codeError', '');
  const res = await fetch('/auth/otp/verify', {
    method: 'POST', credentials: 'include',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({phone_number: currentPhone, code, invite_code: inviteCodeFromUrl()}),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    setError('codeError', data.detail || 'Incorrect code');
    document.querySelectorAll('.code-boxes input').forEach(b => b.value = '');
    document.querySelector('.code-boxes input').focus();
    return;
  }
  location.href = '/workspace';
}

document.querySelectorAll('.code-boxes input').forEach((box, i, all) => {
  box.addEventListener('input', () => {
    box.value = box.value.replace(/\D/g, '').slice(0, 1);
    if (box.value && i < all.length - 1) all[i + 1].focus();
    const code = Array.from(all).map(b => b.value).join('');
    if (code.length === 6) verifyCode(code);
  });
  box.addEventListener('keydown', (e) => {
    if (e.key === 'Backspace' && !box.value && i > 0) all[i - 1].focus();
  });
});

document.getElementById('phoneInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') sendCode();
});
"""
    return _app_page("Sign in", body, script, extra_head=_LOGIN_STYLE)


def render_settings_page() -> str:
    body = f"""
<div class="app-shell">
  {_sidebar("settings")}
  <div class="phone">
    <button class="hamburger" onclick="toggleDrawer()"><span></span><span></span><span></span></button>
    <div class="content" id="content">
      <div class="center-page">Loading&hellip;</div>
    </div>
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
  renderSidebarFooter(me.name, me.phone_number, me.avatar_url);
  const el = document.getElementById('content');
  el.innerHTML = `
    <div class="section">
      <span class="section-title">Data controls</span>
      <span class="section-hint">Control how your data is used</span>
      <div class="box" style="display:flex;align-items:flex-start;justify-content:space-between;gap:14px">
        <span style="flex:1;min-width:0">
          <span class="row-label">Improve Wi for everyone</span>
          <span class="row-sub" style="display:block;margin-top:4px">Your data may be used in training to improve Wi for everyone. We take steps to protect your privacy.</span>
        </span>
        <label class="switch">
          <input type="checkbox" id="improveToggle" ${improveWithData(me) ? 'checked' : ''} onchange="toggleImprove()">
          <span class="switch-track"></span>
        </label>
      </div>
    </div>

    <div class="section">
      <span class="section-title">Account management</span>
      <span class="section-hint">Manage your account and associated data</span>
      <div class="box" style="display:flex;align-items:center;justify-content:space-between;gap:14px">
        <span style="flex:1;min-width:0">
          <span class="row-label">Delete account</span>
          <span class="row-sub" style="display:block;margin-top:4px">Permanently delete your account and associated data.</span>
        </span>
        <button class="btn btn-danger" onclick="deleteAccount()">Delete</button>
      </div>
    </div>
  `;
}

function improveWithData(me) {
  return !me.preferences || me.preferences.improve_with_data !== false;
}

function escapeHtml(s) {
  const d = document.createElement('div'); d.innerText = s; return d.innerHTML;
}

async function toggleImprove() {
  const checked = document.getElementById('improveToggle').checked;
  await fetch('/api/me', {
    method: 'PATCH', credentials: 'include',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({preferences: {improve_with_data: checked}}),
  });
}

async function deleteAccount() {
  if (!confirm('Permanently delete your account and all associated data? This cannot be undone.')) return;
  const res = await fetch('/api/me', {method: 'DELETE', credentials: 'include'});
  if (res.ok) { location.href = '/login'; } else { alert('Could not delete account - try again shortly'); }
}

loadMe();
"""
    return _app_page("Settings", body, script)


def render_workspace_page() -> str:
    body = f"""
<div class="app-shell">
  {_sidebar("workspace")}
  <div class="phone">
    <button class="hamburger" onclick="toggleDrawer()"><span></span><span></span><span></span></button>
    <div class="content" id="content">
      <div class="center-page">Loading&hellip;</div>
    </div>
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

const PHONE_ICON = '<svg width="13" height="13" viewBox="0 0 24 24" fill="#fff"><path d="M6.62 10.79a15.05 15.05 0 0 0 6.59 6.59l2.2-2.2a1 1 0 0 1 1.02-.24c1.12.37 2.33.57 3.57.57a1 1 0 0 1 1 1V20a1 1 0 0 1-1 1C10.61 21 3 13.39 3 4a1 1 0 0 1 1-1h3.5a1 1 0 0 1 1 1c0 1.24.2 2.45.57 3.57a1 1 0 0 1-.25 1.02l-2.2 2.2z"/></svg>';

const CONNECTOR_ICONS = {
  google: '<svg width="18" height="18" viewBox="0 0 48 48"><path fill="#4285F4" d="M45.12 24.5c0-1.56-.14-3.06-.4-4.5H24v8.51h11.84c-.51 2.75-2.06 5.08-4.39 6.64v5.52h7.11c4.16-3.83 6.56-9.47 6.56-16.17z"/><path fill="#34A853" d="M24 46c5.94 0 10.92-1.97 14.56-5.33l-7.11-5.52c-1.97 1.32-4.49 2.1-7.45 2.1-5.73 0-10.58-3.87-12.31-9.07H4.34v5.7C7.96 41.07 15.4 46 24 46z"/><path fill="#FBBC05" d="M11.69 28.18C11.25 26.86 11 25.45 11 24s.25-2.86.69-4.18v-5.7H4.34C2.85 17.09 2 20.45 2 24s.85 6.91 2.34 9.88l7.35-5.7z"/><path fill="#EA4335" d="M24 10.75c3.23 0 6.13 1.11 8.41 3.29l6.31-6.31C34.91 4.18 29.93 2 24 2 15.4 2 7.96 6.93 4.34 14.12l7.35 5.7c1.73-5.2 6.58-9.07 12.31-9.07z"/></svg>',
};

function connectorRow(c, demoAvailable) {
  const icon = CONNECTOR_ICONS[c.key] || escapeHtml(c.name[0]);
  if (c.connected) {
    const desc = `Connected as ${escapeHtml(c.google_email || '')}${c.is_demo ? ' <span class="pill ok" style="margin-left:6px">Demo</span>' : ''}`;
    return `
      <div class="connector">
        <span class="connector-tile">${icon}</span>
        <span style="flex:1;min-width:0">
          <span class="row-label">${escapeHtml(c.name)}</span>
          <span class="row-sub">${desc}</span>
        </span>
        <button class="btn" onclick="disconnectConnector('${c.key}')">Disconnect</button>
      </div>`;
  }
  const connectHref = (c.key === 'google' && demoAvailable) ? '/connect/google/choose' : '/connect/google';
  return `
    <div class="connector">
      <span class="connector-tile">${icon}</span>
      <span style="flex:1;min-width:0">
        <span class="row-label">${escapeHtml(c.name)}</span>
        <span class="row-sub">Not connected</span>
      </span>
      <button class="btn" onclick="location.href='${connectHref}'">Connect</button>
    </div>`;
}

const COMING_SOON_SOURCES = ['Outlook', 'Linear', 'Notion', 'GitHub'];

function comingSoonRow(name) {
  return `
    <div class="connector">
      <span class="connector-tile" style="background:#f3f4f2;color:#8a949c">${escapeHtml(name[0])}</span>
      <span style="flex:1;min-width:0">
        <span class="row-label">${escapeHtml(name)}</span>
        <span class="row-sub">Coming soon</span>
      </span>
      <button class="btn" disabled style="opacity:.45;cursor:default">Connect</button>
    </div>`;
}

const MESSAGES_ICON = '<svg width="13" height="13" viewBox="0 0 24 24" fill="#fff"><path d="M12 2C6.48 2 2 5.94 2 10.8c0 2.62 1.3 4.96 3.36 6.56L4 22l4.76-1.9c1.02.27 2.1.4 3.24.4 5.52 0 10-3.94 10-8.8S17.52 2 12 2z"/></svg>';

function contactRow(label, phoneNumber, channelKey, active) {
  const trailing = active ? '<span class="pill ok">Active</span>' : '<span class="chevron">&rsaquo;</span>';
  const icon = channelKey === 'whatsapp' ? PHONE_ICON : MESSAGES_ICON;
  return `
    <div class="row clickable" onclick="setChannel('${channelKey}')">
      <span class="row-icon row-icon-whatsapp">${icon}</span>
      <span style="flex:1;min-width:0">
        <span class="row-label">${escapeHtml(label)}</span>
        <span class="row-sub">${phoneNumber ? escapeHtml(phoneNumber) : 'Not set'}</span>
      </span>
      ${trailing}
    </div>`;
}

function render(ws) {
  renderSidebarFooter(ws.name, ws.phone_number, ws.avatar_url);
  const el = document.getElementById('content');
  el.innerHTML = `
    <div class="section">
      <span class="section-title">Contact</span>
      <span class="section-hint">Ways to reach Wi directly</span>
      <div class="box rows">
        ${contactRow('Messages', ws.phone_number, 'messages', ws.reply_channel === 'messages')}
        ${contactRow('WhatsApp', ws.phone_number, 'whatsapp', ws.reply_channel === 'whatsapp')}
      </div>
    </div>
    <div class="section">
      <span class="section-title">Sources</span>
      <span class="section-hint">Tools your Wi agent can use</span>
      ${ws.connectors.map(c => connectorRow(c, ws.demo_account_available)).join('')}
      ${COMING_SOON_SOURCES.map(comingSoonRow).join('')}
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
  if (!res.ok) return;
  const ws = await res.json();
  render(ws);
  if (channel === 'whatsapp') openWhatsapp(ws.wi_whatsapp_number);
}

function openWhatsapp(wiWhatsappNumber) {
  // Wi's own WhatsApp Business number - this opens a chat *to* Wi, not to
  // the signed-in user's own number.
  const digits = wiWhatsappNumber.replace(/\D/g, '');
  window.open(`https://wa.me/${digits}`, '_blank', 'noopener');
}

async function disconnectConnector(key) {
  if (!confirm('This will stop Wi from accessing this account and permanently delete everything Wi has learned from it. This cannot be undone.')) return;
  const res = await fetch(`/api/connectors/${key}/disconnect`, {method: 'POST', credentials: 'include'});
  if (res.ok) render(await res.json()); else alert('Could not disconnect');
}

loadWorkspace();
"""
    return _app_page("Workspace", body, script)


def render_invite_page() -> str:
    body = f"""
<div class="app-shell">
  {_sidebar("invite")}
  <div class="phone">
    <button class="hamburger" onclick="toggleDrawer()"><span></span><span></span><span></span></button>
    <div class="content" id="content">
      <div class="center-page">Loading&hellip;</div>
    </div>
  </div>
</div>
{_drawer("invite")}
"""
    script = _DRAWER_SCRIPT + r"""
async function loadInvite() {
  const meRes = await fetch('/api/me', {credentials: 'include'});
  if (meRes.status === 401) { location.href = '/login'; return; }
  const me = await meRes.json();
  renderSidebarFooter(me.name, me.phone_number, me.avatar_url);

  const res = await fetch('/api/me/invite', {credentials: 'include'});
  const invite = await res.json();
  render(invite);
}

function inviteUrl(code) {
  return `${location.origin}/login?invite=${code}`;
}

function render(invite) {
  const el = document.getElementById('content');
  const url = inviteUrl(invite.invite_code);
  const countLabel = invite.invited_count === 1 ? '1 person has joined' : `${invite.invited_count} people have joined`;
  el.innerHTML = `
    <div class="section">
      <span class="section-title">Invite people</span>
      <span class="section-hint">Share your link - anyone who has it can join, for as long as Wi has room.</span>
      <div class="box" style="display:flex;align-items:center;gap:10px">
        <input type="text" id="inviteLinkInput" value="${url}" readonly
          style="flex:1;border:none;background:transparent;font-family:inherit;font-size:13.5px;color:#0f2436;outline:none">
        <button class="btn btn-primary" id="copyBtn" onclick="copyInviteLink()">Copy</button>
      </div>
      <span class="row-sub" style="margin-top:2px">${countLabel} using your link.</span>
    </div>
  `;
}

async function copyInviteLink() {
  const input = document.getElementById('inviteLinkInput');
  const btn = document.getElementById('copyBtn');
  try {
    await navigator.clipboard.writeText(input.value);
  } catch (e) {
    input.select();
    document.execCommand('copy');
  }
  const original = btn.textContent;
  btn.textContent = 'Copied';
  setTimeout(() => { btn.textContent = original; }, 1500);
}

function escapeHtml(s) {
  const d = document.createElement('div'); d.innerText = s || ''; return d.innerHTML;
}

loadInvite();
"""
    return _app_page("Invite people", body, script)
