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
  .page-title { font-family: 'Source Serif 4', Georgia, serif; font-size: 21px; color: #0f2436; display: block; }
  .page-sub { font-size: 13.5px; color: #6b7681; display: block; margin-top: 4px; }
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
    circle_class = ' class="active"' if active == "circle" else ""
    usage_class = ' class="active"' if active == "usage" else ""
    return f"""
<nav class="sidebar">
  <div class="sidebar-brand"><img src="/static/wi-logo.png" alt="Wi" width="26" height="25"></div>
  <a{workspace_class} href="/workspace">Workspace</a>
  <a{circle_class} href="/circle">Circle Intelligence</a>
  <a{invite_class} href="/invite">Invite people</a>
  <a{usage_class} href="/usage">Usage &amp; credits</a>
  <a{settings_class} href="/settings">Settings</a>
  <a href="#" onclick="fetch('/auth/logout',{{method:'POST'}}).then(()=>location.href='/login')">Log out</a>
  <div class="sidebar-footer" id="sidebarFooter"></div>
</nav>
"""


def _drawer(active: str) -> str:
    settings_class = ' class="active"' if active == "settings" else ""
    workspace_class = ' class="active"' if active == "workspace" else ""
    invite_class = ' class="active"' if active == "invite" else ""
    circle_class = ' class="active"' if active == "circle" else ""
    usage_class = ' class="active"' if active == "usage" else ""
    settings_link = f'<a{settings_class} href="/settings">Settings</a>'
    workspace_link = f'<a{workspace_class} href="/workspace">Workspace</a>'
    invite_link = f'<a{invite_class} href="/invite">Invite people</a>'
    circle_link = f'<a{circle_class} href="/circle">Circle Intelligence</a>'
    usage_link = f'<a{usage_class} href="/usage">Usage &amp; credits</a>'
    return f"""
<div class="drawer-overlay" id="drawer">
  <div class="drawer">
    {workspace_link}
    {circle_link}
    {invite_link}
    {usage_link}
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


def render_demo_intro_page() -> str:
    """demo.getwi.app-only landing step shown before /login's phone-entry
    form - a single animated intro, then "Get started" hands off to /login.
    beta.getwi.app skips straight to /login (see main.py's landing_page,
    gated on host_mode.is_demo_host) and never renders this.
    """
    body = """
<div class="login-wrap" style="text-align:center">
  <img src="/static/demo-intro.gif" alt="Wi" style="width:100%;max-width:320px;border-radius:20px;margin:0 auto 28px;display:block">
  <h1 style="text-align:center">Meet Wi</h1>
  <p class="login-sub" style="text-align:center">Your AI assistant that already knows your world - try the live demo.</p>
  <a class="btn-dark" style="text-decoration:none" href="/login">Get started &rarr;</a>
</div>
"""
    return _app_page("Wi - Demo", body, extra_head=_LOGIN_STYLE)


def render_login_page(is_demo: bool = False) -> str:
    """One page, one URL - phoneStep/codeStep toggle via JS instead of a
    server round-trip per step, and both fetch() the real JSON endpoints
    (/auth/otp/request, /auth/otp/verify) directly rather than posting to
    a dedicated /login/* route, so the address bar never changes and a
    failed/retried step never re-navigates.

    OTP (and the Google connection - see api/workspace.py's
    connect_demo_google) is strictly host-gated, unlike Circle visibility
    (circle/demo.py), which also checks config.AppConfig.demo_phone_allowlist
    directly - a whitelisted beta.getwi.app number still goes through real
    OTP here. Two flags carry this host check through, kept separate on
    purpose (2026-11-02): is_demo (this param, from host_mode.is_demo_host,
    read once at page load) decides whether /workspace is reached directly
    or via a "Connect your WhatsApp" step first. requestDemoMode (JS, set
    per /auth/otp/request call from its demo_mode field - the same
    is_demo_host check, just re-read per request rather than assumed from
    page load) decides the dummy-code auto-fill/auto-submit
    (DEMO_DUMMY_OTP_CODE in main.py, autoFillDemoCode() here). Anyone else
    gets real WhatsApp delivery (2026-10-26, see otp.py) - no auto-fill,
    they read the code off their own phone and type it in.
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
      <input type="tel" id="phoneInput" placeholder="55500 00000" inputmode="numeric" autofocus required pattern="[0-9]{{10}}" maxlength="10">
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

  <div id="whatsappLinkStep" style="display:none">
    <h1>Connect your WhatsApp</h1>
    <p class="login-sub">Send Wi a quick WhatsApp message so it can recognize you there too.</p>
    <p class="login-error" id="whatsappLinkError" style="display:none"></p>
    <a class="btn-dark" id="whatsappLinkBtn" style="text-decoration:none;margin-bottom:14px" target="_blank" rel="noopener">Message Wi on WhatsApp &rarr;</a>
    <p class="login-sub" id="whatsappLinkStatus" style="text-align:center">Waiting for your message&hellip;</p>
    <p class="login-links" style="text-align:center">
      <a onclick="skipWhatsappLink()">Skip for now</a>
    </p>
  </div>
</div>
"""
    script = f"const IS_DEMO = {'true' if is_demo else 'false'};\n" + r"""
let currentPhone = '';
let currentWaitlistPhone = '';
let resendTimer = null;
// Per-request, from /auth/otp/request's demo_mode field (host_mode.
// is_demo_host, re-read per request rather than assumed from page load).
// Drives the dummy-OTP auto-fill below - see render_login_page's own
// docstring for why this and the page-load IS_DEMO constant are kept as
// two separate flags despite currently agreeing on the same host check.
let requestDemoMode = false;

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

// Best-effort: guess the visitor's country from their IP so the dial code
// picker starts on a sane default instead of always showing India. Silently
// keeps the hardcoded default on any failure (blocked request, no match, etc).
async function detectCountryFromIP() {
  try {
    const res = await fetch('https://ipwho.is/');
    const data = await res.json();
    if (!data || data.success === false || !data.country_code) return;
    const match = COUNTRIES.find(([, iso2]) => iso2 === data.country_code);
    if (match) selectCountryQuiet(match[2], match[1]);
  } catch (e) {
    // ignore - keep default
  }
}

function selectCountryQuiet(dial, iso2) {
  selectedDial = dial;
  document.getElementById('ccTriggerLabel').textContent = `${flagEmoji(iso2)} +${dial}`;
}

detectCountryFromIP();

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
  const digits = document.getElementById('phoneInput').value.replace(/\D/g, '');
  setError('phoneError', '');
  if (digits.length !== 10) { setError('phoneError', 'Enter a valid 10-digit phone number.'); return; }
  const phone = fullPhone();
  const btn = document.getElementById('sendBtn');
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
    requestDemoMode = !!data.demo_mode;
    document.getElementById('codePhoneDisplay').textContent = phone;
    document.getElementById('phoneStep').style.display = 'none';
    document.getElementById('codeStep').style.display = 'block';
    const boxes = document.querySelectorAll('.code-boxes input');
    boxes.forEach(b => b.value = '');
    showCodeSentMessage();
    if (requestDemoMode) {
      autoFillDemoCode();
    } else {
      boxes[0].focus();
      startResendTimer();
    }
  } finally {
    btn.disabled = false;
  }
}

function showCodeSentMessage() {
  // Real WhatsApp delivery now (2026-10-26) - the backend never hands
  // the code back to this page at all, so there's nothing left to
  // auto-fill or auto-verify for most logins. demo_mode (see
  // requestDemoMode/DEMO_DUMMY_OTP_CODE/autoFillDemoCode) is the one
  // exception - that visitor's phone should never need a real send,
  // whether they're on demo.getwi.app or just allowlisted for demo on beta.
  const hint = document.getElementById('devCodeHint');
  hint.textContent = requestDemoMode
    ? 'Demo mode - signing you in automatically...'
    : 'We sent a code to your WhatsApp - enter it below.';
  hint.style.display = 'block';
}

function autoFillDemoCode() {
  // Visually fills each box like a real code arriving, then verifies -
  // "automatic" should still look like something happened, not teleport
  // straight to codeStep vanishing with no explanation.
  const boxes = document.querySelectorAll('.code-boxes input');
  const digits = '000000'.split('');
  digits.forEach((digit, i) => {
    setTimeout(() => {
      boxes[i].value = digit;
      if (i === digits.length - 1) verifyCode(digits.join(''));
    }, 120 * (i + 1));
  });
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
  if (res.ok) { requestDemoMode = !!data.demo_mode; showCodeSentMessage(); startResendTimer(); }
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
  if (IS_DEMO) {
    document.getElementById('codeStep').style.display = 'none';
    document.getElementById('whatsappLinkStep').style.display = 'block';
    startWhatsappLink();
    return;
  }
  location.href = '/workspace';
}

let whatsappPollTimer = null;

async function startWhatsappLink() {
  setError('whatsappLinkError', '');
  try {
    const res = await fetch('/api/whatsapp-link/start', {method: 'POST', credentials: 'include'});
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      setError('whatsappLinkError', data.detail || 'Could not set up WhatsApp linking - you can skip this for now.');
      return;
    }
    document.getElementById('whatsappLinkBtn').href = data.wa_link;
    clearInterval(whatsappPollTimer);
    whatsappPollTimer = setInterval(() => pollWhatsappLink(data.code), 3000);
  } catch (e) {
    setError('whatsappLinkError', 'Could not set up WhatsApp linking - you can skip this for now.');
  }
}

async function pollWhatsappLink(code) {
  try {
    const res = await fetch(`/api/whatsapp-link/status?code=${encodeURIComponent(code)}`, {credentials: 'include'});
    const data = await res.json().catch(() => ({}));
    if (!res.ok) return;
    if (data.linked) {
      clearInterval(whatsappPollTimer);
      const status = document.getElementById('whatsappLinkStatus');
      status.textContent = data.display_name ? `Connected as ${data.display_name}!` : 'Connected!';
      status.style.color = '#5b8f13';
      setTimeout(() => { location.href = '/workspace'; }, 1200);
    } else if (data.expired) {
      clearInterval(whatsappPollTimer);
      document.getElementById('whatsappLinkStatus').textContent = 'That link expired - you can skip this for now.';
    }
  } catch (e) {
    // transient - next poll tick retries
  }
}

function skipWhatsappLink() {
  clearInterval(whatsappPollTimer);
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
    <div>
      <span class="page-title">Settings</span>
      <span class="page-sub">Manage your account and how Wi uses your data</span>
    </div>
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
  sms: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none"><rect x="2" y="4" width="20" height="14" rx="3" stroke="#0f2436" stroke-width="1.8"/><path d="M6 9h12M6 13h7" stroke="#0f2436" stroke-width="1.8" stroke-linecap="round"/></svg>',
};

function connectorRow(c, isDemoHost) {
  const icon = CONNECTOR_ICONS[c.key] || escapeHtml(c.name[0]);
  if (c._importing) {
    return `
      <div class="connector">
        <span class="connector-tile">${icon}</span>
        <span style="flex:1;min-width:0">
          <span class="row-label">${escapeHtml(c.name)}</span>
          <span class="row-sub">Importing messages&hellip;</span>
        </span>
        <button class="btn" disabled style="opacity:.6;cursor:default">Connecting&hellip;</button>
      </div>`;
  }
  if (c.connected) {
    const desc = c.key === 'sms'
      ? 'Connected'
      : `Connected as ${escapeHtml(c.google_email || '')}${c.is_demo ? ' <span class="pill ok" style="margin-left:6px">Demo</span>' : ''}`;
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
  // The domain alone decides which Google connect path a visitor gets -
  // demo.getwi.app always clones the demo account instantly, every other
  // domain (beta.getwi.app) always goes to real Google OAuth, regardless
  // of the phone allowlist (that only affects Circle visibility, see
  // circle/demo.py). No "pick one" page - see host_mode.is_demo_host.
  const onclick = c.key === 'sms' ? 'connectSms()'
    : (c.key === 'google' && isDemoHost) ? 'connectDemoGoogle()'
    : `location.href='/connect/google'`;
  return `
    <div class="connector">
      <span class="connector-tile">${icon}</span>
      <span style="flex:1;min-width:0">
        <span class="row-label">${escapeHtml(c.name)}</span>
        <span class="row-sub">Not connected</span>
      </span>
      <button class="btn" onclick="${onclick}">Connect</button>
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

function contactRow(label, phoneNumber, channelKey, active, disabled) {
  // Messages (plain SMS, via /webhooks/sms + sms_sender.py) now has a real
  // delivery pipeline, same as WhatsApp - both render as an ordinary
  // clickable row.
  //
  // `disabled` grays the row out as "Coming soon" instead - used only on
  // demo.getwi.app for the Messages channel (see render()'s call site):
  // demo visitors share one demo Google account, so a working SMS/Messages
  // channel there would let any visitor message as if they were that
  // shared account. beta.getwi.app is unaffected, even for an allowlisted
  // number - the phone allowlist only affects Circle visibility, never
  // which Google account gets connected (see circle/demo.py).
  if (disabled) {
    const icon = channelKey === 'messages' ? MESSAGES_ICON : PHONE_ICON;
    return `
      <div class="row" style="opacity:.45">
        <span class="row-icon row-icon-whatsapp">${icon}</span>
        <span style="flex:1;min-width:0">
          <span class="row-label">${escapeHtml(label)}</span>
          <span class="row-sub">Coming soon</span>
        </span>
      </div>`;
  }
  const trailing = active ? '<span class="pill ok">Active</span>' : '<span class="chevron">&rsaquo;</span>';
  const icon = channelKey === 'messages' ? MESSAGES_ICON : PHONE_ICON;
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

let currentWs = null;

function render(ws) {
  currentWs = ws;
  renderSidebarFooter(ws.name, ws.phone_number, ws.avatar_url);
  const el = document.getElementById('content');
  el.innerHTML = `
    <div>
      <span class="page-title">Workspace</span>
      <span class="page-sub">Where Wi gets its context, and how to reach it</span>
    </div>
    <div class="section">
      <span class="section-title">Contact</span>
      <span class="section-hint">Ways to reach Wi directly</span>
      <div class="box rows">
        ${contactRow('Messages', ws.phone_number, 'messages', ws.reply_channel === 'messages', ws.is_demo_host)}
        ${contactRow('WhatsApp', ws.phone_number, 'whatsapp', ws.reply_channel === 'whatsapp')}
      </div>
    </div>
    <div class="section">
      <span class="section-title">Sources</span>
      <span class="section-hint">Tools your Wi agent can use</span>
      ${ws.connectors.map(c => connectorRow(c, ws.is_demo_host)).join('')}
      ${COMING_SOON_SOURCES.map(comingSoonRow).join('')}
    </div>
  `;
}

function escapeHtml(s) {
  const d = document.createElement('div'); d.innerText = s || ''; return d.innerHTML;
}

async function setChannel(channel) {
  // Safari only allows window.open() when it's still directly tied to the
  // user's click - one that fires after an await, even a fast one, gets
  // blocked ("pop-up window blocked"). Chrome is lenient about this gap,
  // which is why this worked there but not in Safari. Opening a blank tab
  // synchronously here, before any await, keeps it tied to the gesture;
  // the real wa.me URL gets written into it once the fetch response is
  // back. Deliberately no "noopener" on this open() call - that makes
  // window.open() return null in every browser per spec, which would
  // break the whatsappTab.location.href assignment below universally.
  const whatsappTab = channel === 'whatsapp' ? window.open('', '_blank') : null;
  const res = await fetch('/api/workspace/contact-channel', {
    method: 'PATCH', credentials: 'include',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({reply_channel: channel}),
  });
  if (!res.ok) { if (whatsappTab) whatsappTab.close(); return; }
  const ws = await res.json();
  render(ws);
  if (whatsappTab) openWhatsapp(whatsappTab, ws.wi_whatsapp_number, ws.wi_whatsapp_join_code);
  // sms: has no web fallback the way wa.me does (that's a real webpage;
  // this is a bare URI scheme) - it only does anything where the OS has
  // an SMS handler registered (a phone, or a Mac paired to an iPhone via
  // Continuity). A plain desktop browser with neither will see nothing
  // happen, same as clicking a tel: link with no softphone installed -
  // that's the browser/OS being correct, not this call failing. Same-tab
  // navigation, not a new tab: unlike wa.me there's no page to show if
  // the scheme isn't handled, so a popup here would just be left blank.
  if (channel === 'messages' && ws.wi_sms_number) {
    window.location.href = 'sms:' + ws.wi_sms_number;
  }
}

function openWhatsapp(whatsappTab, wiWhatsappNumber, joinCode) {
  // Wi's own WhatsApp Business number (direct Meta Graph API, 2026-10 -
  // Twilio removed) - this opens a chat *to* Wi, not to the signed-in
  // user's own number. joinCode is always empty now (no sandbox opt-in
  // step on a real WhatsApp Business number) - the param is kept only so
  // this function's signature doesn't need to change if a join-phrase
  // requirement ever comes back for some other reason.
  const digits = wiWhatsappNumber.replace(/\D/g, '');
  const url = joinCode
    ? `https://wa.me/${digits}?text=${encodeURIComponent('join ' + joinCode)}`
    : `https://wa.me/${digits}`;
  whatsappTab.location.href = url;
}

async function disconnectConnector(key) {
  if (!confirm('This will stop Wi from accessing this account and permanently delete everything Wi has learned from it. This cannot be undone.')) return;
  const res = await fetch(`/api/connectors/${key}/disconnect`, {method: 'POST', credentials: 'include'});
  if (res.ok) render(await res.json()); else alert('Could not disconnect');
}

// Instant demo clone, no real Google OAuth - only ever called from the
// demo domain (connectorRow only wires this onclick when isDemoHost is
// true), and the endpoint itself double-checks the same thing server
// side (see api/workspace.py's connect_demo_google).
async function connectDemoGoogle() {
  const res = await fetch('/api/connectors/google/connect-demo', {method: 'POST', credentials: 'include'});
  if (res.status === 401) { location.href = '/login'; return; }
  if (res.ok) { render(await res.json()); return; }
  const data = await res.json().catch(() => ({}));
  alert(data.detail || 'Could not set up the demo account');
}

// No real SMS integration exists behind this (see api/workspace.py's
// connect_sms docstring) - the delay below is purely so clicking Connect
// doesn't just instantly flip to Connected, which would look fake in the
// opposite direction. Mutates the in-memory connector entry directly
// (no server round-trip yet) so the "Importing messages..." state shows
// immediately on click, matching how a real import would feel.
async function connectSms() {
  if (!currentWs) return;
  const sms = currentWs.connectors.find(c => c.key === 'sms');
  if (!sms) return;
  sms._importing = true;
  render(currentWs);
  await new Promise(resolve => setTimeout(resolve, 1800));
  const res = await fetch('/api/connectors/sms/connect', {method: 'POST', credentials: 'include'});
  if (res.status === 401) { location.href = '/login'; return; }
  if (!res.ok) { sms._importing = false; render(currentWs); alert('Could not connect'); return; }
  render(await res.json());
}

loadWorkspace();
"""
    return _app_page("Workspace", body, script)


_CIRCLE_STYLE = """
<style>
  /* .content's shared 34px gap (built for Settings/Workspace's widely
     separated sections) is too loose for this page's tight header block -
     .ci-topbar's own gap above already spaces its internal pieces. */
  #content { gap: 14px; }
  .ci-topbar { display: flex; flex-direction: column; gap: 10px; margin-bottom: 0; }
  .ci-head { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between; gap: 14px; }
  .ci-title { font-family: 'Source Serif 4', Georgia, serif; font-size: 21px; color: #0f2436; display: block; }
  .ci-sub { font-size: 13.5px; color: #6b7681; display: block; margin-top: 4px; }
  .ci-rule { border-top: 2px solid #0f2436; }
  .ci-best-strip { margin-top: 14px; background: #fff; border: 1px solid rgba(15,36,54,.1); border-radius: 16px;
    padding: 14px 16px; display: flex; flex-wrap: wrap; align-items: center; gap: 10px 18px; }
  .ci-search-wrap { position: relative; }
  .ci-search { display: flex; align-items: center; gap: 8px; background: #fff; border: 1px solid rgba(15,36,54,.15);
    border-radius: 11px; padding: 6px 11px; }
  .ci-search svg { flex: none; width: 15px; height: 15px; }
  .ci-search input { border: none; outline: none; flex: 1; font-family: inherit; font-size: 13.5px; background: none; }
  .ci-search:focus-within { border-color: #0f2436; box-shadow: 0 0 0 3px rgba(140,191,38,.25); }
  .ci-scope-pill { flex: none; display: flex; align-items: center; gap: 5px; background: #0f2436; color: #fff;
    border-radius: 999px; padding: 3px 5px 3px 9px; font-size: 12px; font-weight: 600; }
  .ci-scope-pill button { width: 15px; height: 15px; border-radius: 50%; background: rgba(255,255,255,.2);
    border: none; color: #fff; font-size: 9px; cursor: pointer; }
  .ci-sug { position: absolute; left: 0; right: 0; top: calc(100% + 6px); background: #fff;
    border: 1px solid rgba(15,36,54,.1); border-radius: 14px; box-shadow: 0 18px 40px rgba(15,36,54,.16);
    padding: 6px 0; max-height: 360px; overflow-y: auto; z-index: 10; }
  .ci-sug-title { padding: 8px 16px 4px; font-size: 11px; font-weight: 700; letter-spacing: .5px; color: #9aa3a9; }
  .ci-sug-item { width: 100%; display: flex; align-items: center; gap: 11px; background: none; border: none;
    padding: 8px 16px; font-family: inherit; text-align: left; cursor: pointer; }
  .ci-sug-item:hover { background: #f7f6f2; }
  .ci-sug-icon { flex: none; width: 26px; height: 26px; border-radius: 50%; background: #efeee9; color: #0f2436;
    font-size: 12px; font-weight: 700; display: flex; align-items: center; justify-content: center; }
  .ci-sug-label { display: block; font-size: 14px; color: #0f2436; }
  .ci-sug-sub { display: block; font-size: 12px; color: #6b7681; }
  .ci-overview-bubble { position: absolute; transform: translate(-50%,-50%); box-sizing: border-box;
    border-radius: 50%; border: 2px solid; display: flex; flex-direction: column; align-items: center;
    justify-content: center; gap: 4px; padding: 10px; text-align: center; cursor: pointer;
    transition: transform .15s ease; font-family: inherit; overflow: hidden; }
  .ci-overview-bubble:hover { transform: translate(-50%,-50%) scale(1.04); }
  .ci-bubble-faces { display: flex; padding-left: 6px; flex-shrink: 0; }
  .ci-bubble-faces span { width: 24px; height: 24px; margin-left: -7px; border-radius: 50%; color: #fff;
    font-size: 11px; font-weight: 700; display: flex; align-items: center; justify-content: center;
    border: 1.5px solid #fff; }
  /* Clamped to 2 lines with an ellipsis, not left to wrap freely - the
     bubble's own fixed circular size (see overviewHtml's `size`) has no
     room to grow with it, and overflow:hidden above was silently
     clipping mid-word instead of just not overflowing the page (found
     2026-11-02 via a live screenshot: real topic labels like "Home
     Repair & Contractors · Freelance Taxes" ran straight out of the
     circle and over whatever bubble sat below it). */
  .ci-bubble-topics { font-size: 11.5px; color: #3d4d59; line-height: 1.3; display: -webkit-box;
    -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
  .ci-help-sort { margin-top: 3px; background: #0f2436; border: none; border-radius: 999px; padding: 4px 11px;
    font-family: inherit; font-size: 11.5px; font-weight: 600; color: #fff; cursor: pointer; }
  .ci-sort-panel { position: absolute; left: 50%; bottom: 48px; transform: translateX(-50%); z-index: 8;
    width: min(400px, calc(100% - 28px)); box-sizing: border-box; background: #fff;
    border: 1px solid rgba(15,36,54,.12); border-radius: 16px; box-shadow: 0 18px 40px rgba(15,36,54,.2);
    padding: 16px; animation: wiFade .2s ease both; }
  .ci-sort-opt { background: #fff; border: 1px solid; border-radius: 999px; padding: 6px 12px;
    font-family: inherit; font-size: 13px; font-weight: 600; cursor: pointer; }
  .ci-sort-skip { background: none; border: none; padding: 6px 8px; font-family: inherit; font-size: 13px;
    font-weight: 600; color: #6b7681; cursor: pointer; }
  .ci-sort-done { background: none; border: none; padding: 0; font-family: inherit; font-size: 13.5px;
    font-weight: 600; color: #4a7610; cursor: pointer; }
  .ci-toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 10px; margin-bottom: 14px; }
  .ci-view-toggle { display: flex; background: #efeee9; border-radius: 11px; padding: 3px; gap: 2px; }
  .ci-view-toggle button { background: transparent; border: none; border-radius: 9px; padding: 7px 13px;
    font-family: inherit; font-size: 13.5px; font-weight: 500; color: #0f2436; cursor: pointer; }
  .ci-view-toggle button.active { background: #fff; font-weight: 700; box-shadow: 0 1px 3px rgba(15,36,54,.12); }
  /* nowrap on purpose: .ci-main has flex-basis 0 (takes exactly whatever
     space .ci-panel's fixed width leaves), so the two always sit side by
     side down to genuinely narrow screens, instead of the previous
     flex-basis-vs-container arithmetic (460px + 360px + gap) which could
     force a wrap onto a full-width stack even when there was clearly room
     for both - reported 2026-09-30 via a screenshot showing exactly that
     on a normal-width screen. Only the phone-width media query below
     switches back to a vertical stack, where it's the right call. */
  .ci-cols { display: flex; flex-wrap: nowrap; align-items: flex-start; gap: 16px; }
  .ci-main { flex: 1 1 0; min-width: 0; }
  .ci-graph { position: relative; height: 480px; background: #fff; border: 1px solid rgba(15,36,54,.1);
    border-radius: 18px; overflow: hidden; }
  .ci-node { position: absolute; transform: translate(-50%,-50%); display: flex; flex-direction: column;
    align-items: center; gap: 3px; background: none; border: none; padding: 0; font-family: inherit; cursor: pointer; }
  .ci-node-label { font-size: 12px; font-weight: 600; color: #0f2436; background: rgba(255,255,255,.88);
    border-radius: 6px; padding: 0 4px; white-space: nowrap; }
  .ci-node-badge { position: absolute; right: -12px; top: -8px; border: 1px solid rgba(15,36,54,.15);
    border-radius: 999px; padding: 1px 6px; font-size: 11px; font-weight: 700; font-variant-numeric: tabular-nums; }
  .ci-breadcrumb { font-size: 13px; margin-bottom: 10px; }
  .ci-breadcrumb a { color: #4a7610; font-weight: 600; cursor: pointer; }
  .ci-breadcrumb span { color: #9aa3a9; margin: 0 4px; }
  .ci-legend { position: absolute; left: 0; right: 0; bottom: 0; display: flex; flex-wrap: wrap;
    justify-content: center; align-items: center; gap: 6px 18px; padding: 9px 12px;
    border-top: 1px solid rgba(15,36,54,.07); background: rgba(247,246,242,.92);
    font-size: 12px; color: #6b7681; border-radius: 0 0 18px 18px; z-index: 2; }
  .ci-legend-item { display: flex; align-items: center; gap: 5px; }
  .ci-more-btn { position: absolute; right: 14px; bottom: 46px; background: #fff; border: 1px solid rgba(15,36,54,.15);
    border-radius: 999px; padding: 7px 13px; font-family: inherit; font-size: 13px; font-weight: 600;
    color: #0f2436; cursor: pointer; z-index: 5; }
  .ci-list { background: #fff; border: 1px solid rgba(15,36,54,.1); border-radius: 18px; overflow: hidden; }
  .ci-list-head { display: flex; align-items: center; gap: 10px; padding: 12px 16px; border-bottom: 1px solid rgba(15,36,54,.08);
    font-size: 13px; color: #6b7681; }
  .ci-row { width: 100%; display: flex; flex-wrap: wrap; align-items: center; gap: 10px 16px; background: #fff;
    border: none; border-bottom: 1px solid rgba(15,36,54,.07); padding: 12px 16px; font-family: inherit;
    text-align: left; cursor: pointer; }
  .ci-row:hover { background: #fbfaf7; }
  .ci-avatar { flex: none; box-sizing: border-box; border-radius: 50%; color: #fff; font-weight: 700;
    display: flex; align-items: center; justify-content: center; position: relative; }
  .ci-onwi-dot { position: absolute; right: -2px; bottom: -2px; width: 10px; height: 10px; border-radius: 50%;
    background: #34c759; border: 2px solid #fff; box-sizing: border-box; }
  .ci-chip { display: inline-flex; align-items: center; gap: 5px; border-radius: 999px; padding: 2px 9px;
    font-size: 12px; font-weight: 600; color: #0f2436; }
  .ci-bar-track { height: 5px; border-radius: 3px; background: #efeee9; overflow: hidden; }
  .ci-bar-fill { display: block; height: 100%; }
  .ci-panel { flex: 0 0 340px; width: 340px; max-width: 340px; background: #fff; border: 1px solid rgba(15,36,54,.1);
    border-radius: 18px; overflow: hidden; }
  @media (max-width: 700px) {
    .ci-cols { flex-wrap: wrap; }
    .ci-panel { flex: 1 1 100%; width: 100%; max-width: 100%; }
  }
  .ci-panel-head { padding: 18px 18px 14px; display: flex; align-items: flex-start; gap: 12px;
    border-bottom: 1px solid rgba(15,36,54,.08); }
  .ci-panel-body { padding: 14px 18px 18px; display: flex; flex-direction: column; gap: 16px; }
  .ci-exp-row { border-top: 1px solid rgba(15,36,54,.07); }
  .ci-exp-head { width: 100%; display: flex; flex-direction: column; gap: 6px; background: none; border: none;
    padding: 11px 0; font-family: inherit; text-align: left; cursor: pointer; }
  .ci-exp-body { padding: 4px 0 14px; display: flex; flex-direction: column; gap: 10px; }
  .ci-signal-grid { display: grid; grid-template-columns: auto 1fr auto; align-items: center; gap: 6px 10px; }
  .ci-ev { display: flex; gap: 10px; }
  .ci-ev-bar { flex: none; width: 3px; border-radius: 2px; }
  .ci-ask-panel { background: #fff; border: 1px solid rgba(15,36,54,.1); border-radius: 16px; padding: 14px 16px;
    display: flex; flex-direction: column; gap: 10px; margin-bottom: 16px; }
  .ci-ask-row { display: flex; align-items: center; gap: 9px; background: none; border: none; padding: 0;
    font-family: inherit; cursor: pointer; text-align: left; }
  .ci-rank { flex: none; width: 22px; height: 22px; border-radius: 50%; background: #0f2436; color: #fff;
    font-size: 12px; font-weight: 700; display: flex; align-items: center; justify-content: center; }
  .ci-empty { padding: 24px; text-align: center; color: #6b7681; font-size: 14px; }
</style>
"""


def render_circle_page() -> str:
    """Circle Intelligence - browses the real expertise_* network graph
    (wi_data_access.models.expertise) via /api/circle/*. Only meaningful
    for the one account that data has been populated for; any other
    signed-in user correctly sees empty circles here, not fabricated ones.
    """
    body = f"""
<div class="app-shell">
  {_sidebar("circle")}
  <div class="phone">
    <button class="hamburger" onclick="toggleDrawer()"><span></span><span></span><span></span></button>
    <div class="content" id="content">
      <div class="center-page">Loading&hellip;</div>
    </div>
  </div>
</div>
{_drawer("circle")}
"""
    script = _DRAWER_SCRIPT + r"""
const CIRCLE_COLORS = {
  family: '#b8572f', friends: '#5b3ea8', work: '#1d4f9c', hood: '#1f7a5a', community: '#8a5a00', unsorted: '#6b7681',
};
const CIRCLE_TINTS = {
  family: '#f7e6dd', friends: '#ece7f7', work: '#e3ebf7', hood: '#e0f0e9', community: '#fbefd9', unsorted: '#f1f2f1',
};
// Excludes 'unsorted' on purpose - that bucket is the absence of a real
// assignment, not a group you'd deliberately move someone into.
const ALL_CIRCLES = ['family', 'friends', 'work', 'hood', 'community'];
const CIRCLE_LABELS = {family:'Family', friends:'Friends', work:'Work', hood:'Neighborhood', community:'Community'};

const state = {
  scope: null,        // {type:'circle'|'topic'|'filter', value, label}
  view: 'graph',
  sort: 'tie',
  people: [],
  total: 0,
  overview: null,
  selected: null,     // person detail object
  ask: null,          // {topics, results}
  openTopic: null,
  sorting: false,
  sortQueue: [],
  sortIndex: 0,
  topicBest: null,
};

function escapeHtml(s) {
  const d = document.createElement('div'); d.innerText = s || ''; return d.innerHTML;
}

// Every /api/circle/* fetch below is behind a 30-day session cookie that
// can still expire or get cleared mid-visit - without this, a lapsed
// session made every action past the first page load (opening a person,
// searching, changing a circle) silently do nothing, which read as "the
// UI is broken" rather than "you got signed out" (found 2026-09-30).
function redirectIfUnauthorized(res) {
  if (res.status === 401) { location.href = '/login'; return true; }
  return false;
}

async function loadMe() {
  // Same sidebar-footer (name/phone/avatar) every other signed-in page
  // shows (Workspace, Invite, Usage, Settings) - Circle was the one page
  // that never fetched /api/me at all, so it alone showed an empty
  // footer (found live 2026-11-02). Independent of loadOverview()'s own
  // fetch/redirect - either one redirecting to /login on a lapsed
  // session is fine, they don't need to coordinate.
  const res = await fetch('/api/me', {credentials: 'include'});
  if (redirectIfUnauthorized(res)) return;
  const me = await res.json();
  renderSidebarFooter(me.name, me.phone_number, me.avatar_url);
}

async function loadOverview() {
  const res = await fetch('/api/circle/overview', {credentials: 'include'});
  if (redirectIfUnauthorized(res)) return;
  state.overview = await res.json();
  renderRoot();
}

function scopePillStyle() {
  // A circle scope gets its own circle's color (matching the bubble it was
  // opened from); a topic or filter scope has no single color of its own,
  // so it keeps the neutral dark pill.
  if (state.scope && state.scope.type === 'circle') {
    const color = CIRCLE_COLORS[state.scope.value];
    return `background:${color}`;
  }
  return 'background:#0f2436';
}

function renderRoot() {
  const el = document.getElementById('content');
  el.innerHTML = `
    <div class="ci-topbar">
      <div class="ci-head">
        <div>
          <span class="ci-title">Circle Intelligence</span>
          <span class="ci-sub">The people you know and what they know, built from evidence Wi has seen</span>
        </div>
      </div>
      <div class="ci-rule"></div>
      <div class="ci-search-wrap">
        <div class="ci-search">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none"><circle cx="11" cy="11" r="6.5" stroke="#6b7681" stroke-width="2"></circle><path d="M16 16l4 4" stroke="#6b7681" stroke-width="2" stroke-linecap="round"></path></svg>
          ${state.scope ? `<span class="ci-scope-pill" style="${scopePillStyle()}">${escapeHtml(state.scope.label)}<button onclick="clearScope()">&times;</button></span>` : ''}
          <input id="ciSearchInput" type="text" placeholder="Search people, or ask: who knows about daycare?"
            oninput="onSearchInput(this.value)" onkeydown="onSearchKey(event)"
            onfocus="onSearchFocus()" onblur="setTimeout(()=>hideSuggestions(),150)">
          <span style="font-size:12.5px;color:#9aa3a9">${state.overview ? state.overview.total_people + ' people' : ''}</span>
        </div>
        <div id="ciSug"></div>
      </div>
    </div>
    <div id="ciBody"></div>
  `;
  renderBody();
}

function renderBody() {
  const el = document.getElementById('ciBody');
  if (state.ask) { el.innerHTML = askPanelHtml(state.ask); attachAskHandlers(); return; }
  if (!state.scope) {
    el.innerHTML = overviewHtml(state.overview);
    const graph = document.getElementById('ciOverviewGraph');
    if (graph) enableDrag(graph, '.ci-overview-bubble');
    return;
  }
  el.innerHTML = scopedHtml();
  if (state.view === 'graph') drawGraph();
}

// Fixed, meaningful positions (not a generic layout algorithm) - there are
// only ever 5 named circles (6 with "unsorted"), evenly spaced around a
// pentagon/hexagon centered on "You" so they spread across the whole
// card instead of clustering in one corner (found 2026-10-01: the
// original hand-placed set left the entire right side of the card empty).
// Different x/y radii, not a plain circle - the card is noticeably wider
// than it is tall, and an equal-radius circle would leave the left/right
// edges under-used while nearly clipping top/bottom. Kept well inside the
// edges, not flush against them - a bubble's radius (up to 75px, see the
// size formula below) has to fit between its center and the container
// wall or it gets clipped by .ci-graph's overflow:hidden.
const OVERVIEW_POS = {family: [16, 37], friends: [50, 16], work: [84, 37], hood: [29, 70], community: [71, 70], unsorted: [82, 50]};

function overviewHtml(overview) {
  if (!overview) return '<div class="ci-empty">Loading…</div>';
  if (!overview.total_people) {
    return '<div class="ci-empty">Wi has not built a network graph for this account yet.</div>';
  }
  const cx = 50, cy = 46;
  let lines = backgroundRings(), bubbles = '';
  overview.circles.forEach(c => {
    // An empty "unsorted" bucket draws no bubble at all (below) - it must
    // also draw no line, or the line still points at where an invisible
    // bubble would have been, reading as a stray line to nowhere (found
    // 2026-10-01 against a live screenshot: exactly this line, running
    // off past every real bubble toward the unused bottom-right).
    if (c.key === 'unsorted' && !c.count) return;
    const [x, y] = OVERVIEW_POS[c.key] || [50, 50];
    const tie = c.avg_tie || 0;
    lines += `<line data-key="${c.key}" x1="${cx * 10}" y1="${cy * 10}" x2="${x * 10}" y2="${y * 10}" stroke="${c.color}" stroke-opacity="${(0.2 + tie * 0.4).toFixed(2)}" stroke-width="${(1.5 + tie * 5).toFixed(2)}" vector-effect="non-scaling-stroke"></line>`;
    // This account's 5 circles all sit in the 270-886 range (nothing near
    // zero), so a formula tuned for a wide range clamped every bubble to
    // the same max size - sized against this dataset's real spread instead.
    const size = Math.max(100, Math.min(150, Math.round(60 + Math.sqrt(c.count) * 5)));
    const isUnsorted = c.key === 'unsorted';
    const border = isUnsorted ? `border:2px dashed ${c.color}` : `border-color:${c.color}`;
    const topicsText = isUnsorted ? 'Wi sorts people as you talk' : (c.top_topics.length ? escapeHtml(c.top_topics.join(' · ')) : 'No strong topics yet');
    bubbles += `
      <div class="ci-overview-bubble" data-key="${c.key}" style="left:${x}%;top:${y}%;width:${size}px;height:${size}px;background:${c.tint};${border}" onclick='setScope({type:"circle",value:"${c.key}",label:"${escapeHtml(c.label)}"})'>
        <span style="font-size:13px;font-weight:700;color:${c.color}">${escapeHtml(c.label)}</span>
        <span style="font-size:24px;font-weight:800;color:#0f2436;font-variant-numeric:tabular-nums">${c.count}</span>
        <div class="ci-bubble-faces">${(c.sample_people || []).map(sp => {
          // Dormant (no contact in 6+ months) renders hollow with a
          // dashed border - same visual language the person list/detail
          // already use for "dormant" (see app_ui.py's `hollow` var and
          // the "No contact in 6+ months" label) - not a new convention.
          const style = sp.dormant
            ? `background:#fff;color:${c.color};border:1.5px dashed ${c.color}`
            : `background:${isUnsorted ? '#fff' : c.color};color:${isUnsorted ? c.color : '#fff'};border-color:${c.color}`;
          return `<span style="${style}" title="${sp.dormant ? 'No contact in 6+ months' : ''}">${escapeHtml(sp.initial)}</span>`;
        }).join('')}</div>
        <span class="ci-bubble-topics" style="max-width:${size - 24}px">${topicsText}</span>
        ${isUnsorted ? `<button class="ci-help-sort" onclick="event.stopPropagation();startSort('${escapeHtml(c.label)}')">Help sort</button>` : ''}
      </div>`;
  });
  const svg = `<svg viewBox="0 0 1000 1000" preserveAspectRatio="none" style="position:absolute;inset:0;width:100%;height:100%;pointer-events:none">${lines}</svg>`;
  const center = `<div style="position:absolute;left:${cx}%;top:${cy}%;transform:translate(-50%,-50%)">
    <span style="width:48px;height:48px;border-radius:50%;background:#0f2436;color:#fff;font-size:17px;font-weight:700;display:flex;align-items:center;justify-content:center;box-shadow:0 0 0 6px rgba(140,191,38,.25)">You</span>
  </div>`;
  return `
    <div class="ci-graph" id="ciOverviewGraph" style="height:560px">${svg}${bubbles}${center}</div>
    <div style="margin-top:10px;font-size:12.5px;color:#6b7681">${overview.on_wi_count} of ${overview.total_people} people are on Wi &middot; drag a circle to move it</div>
  `;
}

function viewToggleHtml() {
  return `
    <div class="ci-view-toggle">
      <button class="${state.view === 'graph' ? 'active' : ''}" onclick="setView('graph')">Graph</button>
      <button class="${state.view === 'list' ? 'active' : ''}" onclick="setView('list')">List</button>
    </div>`;
}

function sortPickerHtml() {
  const opts = [['tie', 'Relationship'], ['expertise', 'Expertise'], ['recent', 'Recent']];
  return opts.map(([k, label]) =>
    `<button class="btn" style="${state.sort === k ? 'background:#0f2436;color:#fff' : ''}" onclick="setSort('${k}')">${label}</button>`
  ).join('');
}

function topicBestHtml() {
  if (!state.topicBest || !state.topicBest.results.length) return '';
  const rows = state.topicBest.results.map(r => `
    <button onclick="openPerson('${r.id}')" style="display:flex;align-items:center;gap:9px;background:none;border:none;padding:0;font-family:inherit;cursor:pointer">
      <span style="flex:none;width:22px;height:22px;border-radius:50%;background:#0f2436;color:#fff;font-size:12px;font-weight:700;display:flex;align-items:center;justify-content:center">${r.rank}</span>
      <span style="text-align:left"><span style="display:block;font-size:14.5px;font-weight:700;color:#0f2436;line-height:1.2">${escapeHtml(r.name)}</span><span style="display:block;font-size:12px;color:#6b7681">${escapeHtml(r.line)}</span></span>
    </button>`).join('');
  return `<div class="ci-best-strip"><span style="font-size:13.5px;color:#6b7681">Best people to ask about <b style="color:#0f2436">${escapeHtml(state.topicBest.topic_label)}</b></span>${rows}</div>`;
}

function scopedHtml() {
  const people = state.people;
  const breadcrumb = state.scope
    ? `<div class="ci-breadcrumb"><a onclick="clearScope()">All circles</a><span>&rsaquo;</span><span style="font-weight:600;color:#0f2436">${escapeHtml(state.scope.label)}</span></div>`
    : '';
  return `
    ${breadcrumb}
    ${state.scope && state.scope.type === 'topic' ? topicBestHtml() : ''}
    <div class="ci-toolbar">
      ${viewToggleHtml()}
      <div style="flex:1"></div>
      ${state.view === 'list' ? sortPickerHtml() : ''}
    </div>
    <div class="ci-cols">
      <div class="ci-main">
        ${state.view === 'graph' ? '<div class="ci-graph" id="ciGraph" style="height:560px"></div>' : listHtml(people)}
        ${!people.length ? '<div class="ci-empty">No one matches this view.</div>' : ''}
      </div>
      ${state.selected ? `<div class="ci-panel" id="ciPanel">${personPanelHtml(state.selected)}</div>` : ''}
    </div>
  `;
}

function initialOf(name) { return (name || '?').trim().charAt(0).toUpperCase(); }

// Solid fill = normal contact; hollow with a dashed border in the SAME
// color = no contact in 6+ months (p.dormant) - one visual rule applied
// everywhere a person's avatar renders (list rows, graph nodes, the detail
// panel), so "dormant" always looks the same no matter which view you're in.
function avatarHtml(p, size) {
  const color = CIRCLE_COLORS[p.circle];
  const hollow = p.dormant || p.circle === 'unsorted';
  const bg = hollow ? '#fff' : color;
  const fg = hollow ? color : '#fff';
  const borderStyle = hollow ? 'dashed' : 'solid';
  const dot = p.on_wi ? '<span class="ci-onwi-dot"></span>' : '';
  return `<span class="ci-avatar" style="width:${size}px;height:${size}px;background:${bg};color:${fg};` +
    `border:2px ${borderStyle} ${color};font-size:${Math.round(size * 0.4)}px">${escapeHtml(p.initial)}${dot}</span>`;
}

function backgroundRings() {
  // Same three concentric dashed rings (and the same 500,470/440,400
  // constants) as the original design's graph background - purely
  // decorative depth, not data, so there is no reason for these numbers to
  // differ from that reference.
  return [0.4, 0.68, 0.95].map(r =>
    `<ellipse cx="500" cy="470" rx="${r * 440}" ry="${r * 400}" fill="none" stroke="rgba(15,36,54,.08)" stroke-dasharray="4 6" vector-effect="non-scaling-stroke"></ellipse>`
  ).join('');
}

// Matches the "Professional" (durable expertise) vs "Went through it"
// (situational, first-hand experience) split everywhere a topic chip
// renders, so the same topic always reads the same way whether it is
// glanced at in the list or expanded in the detail panel.
const KIND_STYLE = {
  'Professional': {bg: '#e3ebf7', dot: '#1d4f9c', fg: '#1d4f9c'},
  'Went through it': {bg: '#fbefd9', dot: '#d08a12', fg: '#8a5a00'},
  'Both': {bg: '#ece7f7', dot: '#5b3ea8', fg: '#5b3ea8'},
};
function kindStyle(kind) { return KIND_STYLE[kind] || {bg: '#efeee9', dot: '#6b7681', fg: '#0f2436'}; }

function listHtml(people) {
  const rows = people.map(p => `
    <button class="ci-row" onclick="openPerson('${p.id}')">
      <span style="flex:1 1 190px;min-width:0;display:flex;align-items:center;gap:11px">
        ${avatarHtml(p, 36)}
        <span style="min-width:0"><span style="display:block;font-size:15px;font-weight:700;color:#0f2436">${escapeHtml(p.name)}</span><span style="display:block;font-size:12.5px;color:#6b7681">${escapeHtml(p.role)}</span></span>
      </span>
      <span style="flex:0 0 130px"><span class="ci-chip" style="background:${CIRCLE_TINTS[p.circle]};color:${CIRCLE_COLORS[p.circle]}">${escapeHtml(p.circle_label)}</span></span>
      <span style="flex:0 0 110px;display:flex;flex-direction:column;gap:4px">
        <span style="font-size:12px;color:#6b7681">${p.tie_label} · ${p.tie}</span>
        <span class="ci-bar-track"><span class="ci-bar-fill" style="width:${Math.round(p.tie*100)}%;background:${CIRCLE_COLORS[p.circle]}"></span></span>
      </span>
      <span style="flex:1 1 170px;min-width:0;display:flex;flex-wrap:wrap;gap:5px">
        ${p.top_topics.map(t => { const k = kindStyle(t.kind); return `<span class="ci-chip" style="background:${k.bg}"><span style="width:6px;height:6px;border-radius:50%;background:${k.dot}"></span>${escapeHtml(t.label)} <b>${t.score}</b></span>`; }).join('')}
      </span>
      <span style="flex:0 0 104px;font-size:12.5px;color:${p.dormant ? '#b3261e' : '#6b7681'};text-align:right">${escapeHtml(p.last_contact)}</span>
    </button>`).join('');
  return `<div class="ci-list"><div class="ci-list-head"><span style="flex:1">${state.total} people</span></div>${rows}</div>`;
}

function shortLabel(name) {
  const parts = name.trim().split(' ');
  return parts.length > 1 ? `${parts[0]} ${parts[1].charAt(0)}.` : parts[0];
}

// Anchor each person by index (evenly spread around by angle, and by rank
// out from the centre), then run a short repulsion pass so circles that
// land within 92px of each other or the centre get pushed apart - a pure
// golden-angle spiral spaces points out angularly but never checks actual
// pixel distance, so two people with similar tie strength could still
// land close enough to overlap and hide each other's name (reported
// 2026-09-30 against a live screenshot). Radius is driven by RANK (list
// index), not raw tie value - state.people is already tie-sorted
// descending, so rank still reads as "closer tie = nearer centre," but a
// tie-value radius clusters everyone near the centre whenever the top N
// people happen to share a similar tie score (the common case for a large
// real circle, e.g. hundreds of Work colleagues rated 0.7-0.9) - reported
// 2026-10-01: nodes bunched in the middle instead of using the canvas.
// Coordinates worked out in a fixed 760x560 box - matching .ci-graph's
// ~760px design width - then converted to the percentages every node/line
// already positions with, so this only changes WHERE points land, not how
// anything else reads them. The y-axis gets a 1.25x distance weighting
// throughout because .ci-graph is wider than it is tall (760x560), so an
// unweighted circular distance check would under-space vertically
// relative to how it actually looks on screen.
function placeNodes(people) {
  const W = 760, H = 560, cx = W / 2, cy = H * 0.47;
  const pts = people.map((p, i) => {
    const angle = (-90 + (i + 0.5) * 360 / Math.max(1, people.length)) * Math.PI / 180;
    const r = Math.min(0.95, 0.32 + (i / Math.max(1, people.length - 1)) * 0.63);
    const ax = cx + Math.cos(angle) * r * W * 0.44, ay = cy + Math.sin(angle) * r * H * 0.4;
    return {id: p.id, ax, ay, x: ax, y: ay};
  });
  for (let it = 0; it < 160; it++) {
    for (let i = 0; i < pts.length; i++) {
      const A = pts[i];
      for (let j = i + 1; j < pts.length; j++) {
        const B = pts[j], dx = B.x - A.x, dy = (B.y - A.y) * 1.25, d = Math.hypot(dx, dy) || 1;
        if (d < 92) {
          const push = (92 - d) / 2, ux = dx / d, uy = dy / d;
          A.x -= ux * push; A.y -= uy * push / 1.25;
          B.x += ux * push; B.y += uy * push / 1.25;
        }
      }
      const dx = A.x - cx, dy = (A.y - cy) * 1.25, d = Math.hypot(dx, dy) || 1;
      if (d < 96) { A.x = cx + dx / d * 96; A.y = cy + dy / d * 96 / 1.25; }
      A.x += (A.ax - A.x) * 0.02; A.y += (A.ay - A.y) * 0.02;
      A.x = Math.max(46, Math.min(W - 46, A.x)); A.y = Math.max(56, Math.min(H - 72, A.y));
    }
  }
  const out = {};
  pts.forEach(q => { out[q.id] = {left: q.x / W * 100, top: q.y / H * 100}; });
  return out;
}

function drawGraph() {
  const container = document.getElementById('ciGraph');
  if (!container) return;
  const cap = 15;
  const people = state.people.slice(0, cap);
  const cx = 50, cy = 47;
  const placed = placeNodes(people);
  const positioned = people.map(p => ({p, left: placed[p.id].left, top: placed[p.id].top}));

  const isTopicScope = state.scope && state.scope.type === 'topic';
  const rankById = {};
  if (isTopicScope && state.topicBest) state.topicBest.results.forEach(r => { rankById[r.id] = r.rank; });
  const posById = {};
  positioned.forEach(pos => { posById[pos.p.id] = pos; });

  let lines = backgroundRings();
  positioned.forEach(({p, left, top}) => {
    lines += `<line data-key="${p.id}" x1="${cx * 10}" y1="${cy * 10}" x2="${left * 10}" y2="${top * 10}" stroke="${CIRCLE_COLORS[p.circle]}" stroke-opacity="${(0.15 + p.tie * 0.45).toFixed(2)}" stroke-width="${(1 + p.tie * 2.5).toFixed(2)}" vector-effect="non-scaling-stroke"></line>`;
  });
  // Dotted cross-links to whoever the open panel's person also knows, but
  // only when that connection is itself one of the currently-shown nodes -
  // drawing a line to someone off-screen would just point at nothing.
  if (state.selected && posById[state.selected.id]) {
    const a = posById[state.selected.id];
    (state.selected.knows || []).forEach(k => {
      const b = posById[k.id];
      if (!b) return;
      lines += `<line x1="${a.left * 10}" y1="${a.top * 10}" x2="${b.left * 10}" y2="${b.top * 10}" stroke="#0f2436" stroke-opacity="0.45" stroke-width="1.5" stroke-dasharray="5 5" vector-effect="non-scaling-stroke"></line>`;
    });
  }
  const svg = `<svg viewBox="0 0 1000 1000" preserveAspectRatio="none" style="position:absolute;inset:0;width:100%;height:100%;pointer-events:none">${lines}</svg>`;

  let nodes = '';
  positioned.forEach(({p, left, top}) => {
    const size = Math.round(34 + (p.top_topics.length ? p.top_topics[0].score : 0) * 20);
    const topicScore = isTopicScope ? p.top_topics.find(t => t.topic_id === state.scope.value) : null;
    const rank = rankById[p.id];
    const badge = rank ? '#' + rank : (topicScore ? String(topicScore.score).replace(/^0/, '') : '');
    const badgeHtml = badge
      ? `<span class="ci-node-badge" style="background:${rank ? '#0f2436' : '#fff'};color:${rank ? '#fff' : '#0f2436'}">${escapeHtml(badge)}</span>` : '';
    nodes += `
      <button class="ci-node" data-key="${p.id}" style="left:${left}%;top:${top}%" onclick="openPerson('${p.id}')" title="${escapeHtml(p.name)}">
        <span style="position:relative;display:inline-flex">${avatarHtml(p, size)}${badgeHtml}</span>
        <span class="ci-node-label">${escapeHtml(shortLabel(p.name))}</span>
      </button>`;
  });
  const center = `<div style="position:absolute;left:${cx}%;top:${cy}%;transform:translate(-50%,-50%);display:flex;flex-direction:column;align-items:center;z-index:4">
    <span style="width:44px;height:44px;border-radius:50%;background:#0f2436;color:#fff;font-size:16px;font-weight:700;display:flex;align-items:center;justify-content:center;box-shadow:0 0 0 5px rgba(140,191,38,.25)">You</span>
  </div>`;
  const moreCount = state.people.length - people.length;
  const more = moreCount > 0
    ? `<button class="ci-more-btn" onclick="setView('list')">+${moreCount} more in list</button>` : '';
  const legend = `
    <div class="ci-legend">
      <span>Top ${people.length} by relationship &middot; closer = stronger</span>
      <span class="ci-legend-item"><span style="width:10px;height:10px;box-sizing:border-box;border-radius:50%;border:1.5px dashed #8a949c"></span>Hollow = no contact in 6+ months</span>
      <span class="ci-legend-item"><span style="width:9px;height:9px;border-radius:50%;background:#34c759"></span>On Wi</span>
    </div>`;
  container.innerHTML = svg + nodes + center + more + legend + (state.sorting ? sortingPanelHtml() : '');
  enableDrag(container, '.ci-node');
}

// One question at a time, starting with whoever's already highest-tie
// among the unsorted (state.people is fetched sorted by tie by default) -
// matches "starts with the people you talk to most" rather than a random
// order, so the first few questions are about people worth knowing about.
function startSort(label) {
  state.ask = null; state.selected = null;
  state.scope = {type: 'circle', value: 'unsorted', label};
  state.sorting = true;
  renderRoot();
  loadPeople().then(() => {
    state.sortQueue = state.people.map(p => p.id);
    state.sortIndex = 0;
    if (state.view === 'graph') drawGraph();
  });
}

function sortingPanelHtml() {
  if (state.sortIndex >= state.sortQueue.length) {
    return `<div class="ci-sort-panel">
      <div style="display:flex;align-items:center;justify-content:space-between;gap:12px">
        <span style="font-size:14.5px;color:#0f2436">Everyone is sorted for now.</span>
        <button class="ci-sort-done" onclick="stopSort()">Done</button>
      </div>
    </div>`;
  }
  const id = state.sortQueue[state.sortIndex];
  const p = state.people.find(x => x.id === id);
  if (!p) { state.sortIndex++; return sortingPanelHtml(); }
  return `<div class="ci-sort-panel">
    <div style="display:flex;align-items:center;gap:12px">
      <span class="ci-avatar" style="width:42px;height:42px;background:#eceeed;color:#4a5560;border:2px dashed #8a949c;font-size:16px">${escapeHtml(p.initial)}</span>
      <span style="flex:1;min-width:0">
        <span style="display:block;font-size:15.5px;font-weight:700;color:#0f2436">Who is ${escapeHtml(p.name)}?</span>
        <span style="display:block;margin-top:1px;font-size:12.5px;color:#6b7681">${escapeHtml(p.role)}</span>
      </span>
      <button class="ci-sort-done" onclick="stopSort()">Done</button>
    </div>
    <div style="margin-top:12px;display:flex;flex-wrap:wrap;gap:6px">
      ${ALL_CIRCLES.map(key => `<button class="ci-sort-opt" style="border-color:${CIRCLE_COLORS[key]};color:${CIRCLE_COLORS[key]}" onclick="sortPick('${p.id}','${key}')">${CIRCLE_LABELS[key]}</button>`).join('')}
      <button class="ci-sort-skip" onclick="sortSkip()">Skip</button>
    </div>
    <div style="margin-top:10px;font-size:12px;color:#9aa3a9">${state.sortQueue.length - state.sortIndex} left to sort</div>
  </div>`;
}

async function sortPick(personId, circle) {
  await setCircle(personId, circle);
  state.sortIndex++;
  if (state.view === 'graph') drawGraph(); else renderBody();
}
function sortSkip() { state.sortIndex++; if (state.view === 'graph') drawGraph(); else renderBody(); }
function stopSort() { state.sorting = false; renderBody(); }

// Lets a bubble/node be nudged to a spot the person prefers, purely a
// client-side view preference - it never calls the server (nothing about
// the underlying relationship changed) and resets on the next real
// re-render (a new scope, sort or search), the same way a sticky note
// moved on a real corkboard doesn't survive the board being redrawn.
function enableDrag(container, selector) {
  let dragging = null, startX = 0, startY = 0, startLeft = 0, startTop = 0, moved = false, rect = null;

  function onDown(e) {
    dragging = e.currentTarget;
    moved = false;
    startX = e.clientX; startY = e.clientY;
    rect = container.getBoundingClientRect();
    startLeft = parseFloat(dragging.style.left) || 50;
    startTop = parseFloat(dragging.style.top) || 50;
    try { dragging.setPointerCapture(e.pointerId); } catch (err) {}
  }
  function onMove(e) {
    if (!dragging) return;
    const dx = e.clientX - startX, dy = e.clientY - startY;
    if (Math.abs(dx) > 3 || Math.abs(dy) > 3) moved = true;
    if (!moved) return;
    const leftPct = Math.max(4, Math.min(96, startLeft + dx / rect.width * 100));
    const topPct = Math.max(4, Math.min(96, startTop + dy / rect.height * 100));
    dragging.style.left = leftPct + '%';
    dragging.style.top = topPct + '%';
    const key = dragging.dataset.key;
    const line = key ? container.querySelector(`line[data-key="${CSS.escape(key)}"]`) : null;
    if (line) { line.setAttribute('x2', leftPct * 10); line.setAttribute('y2', topPct * 10); }
  }
  function onUp() {
    if (dragging && moved) {
      dragging.dataset.suppressClick = '1';
      setTimeout(() => { delete dragging.dataset.suppressClick; }, 0);
    }
    dragging = null;
  }
  container.querySelectorAll(selector).forEach(node => {
    node.addEventListener('pointerdown', onDown);
    node.style.cursor = 'grab';
  });
  container.addEventListener('pointermove', onMove);
  container.addEventListener('pointerup', onUp);
  container.addEventListener('pointercancel', onUp);
  container.addEventListener('click', e => {
    const node = e.target.closest(selector);
    if (node && node.dataset.suppressClick === '1') { e.stopPropagation(); e.preventDefault(); }
  }, true);
}

async function loadPeople() {
  const params = new URLSearchParams();
  if (state.scope) {
    if (state.scope.type === 'circle') params.set('circle', state.scope.value);
    if (state.scope.type === 'topic') params.set('topic', state.scope.value);
    if (state.scope.type === 'filter') params.set('filter', state.scope.value);
  }
  params.set('sort', state.sort);
  params.set('limit', '100');
  const res = await fetch(`/api/circle/people?${params}`, {credentials: 'include'});
  if (redirectIfUnauthorized(res)) return;
  const data = await res.json();
  state.people = data.people;
  state.total = data.total;
  renderBody();
}

function setScope(scope) {
  state.scope = scope; state.ask = null; state.selected = null; state.topicBest = null;
  document.getElementById('ciSearchInput').value = '';
  hideSuggestions();
  renderRoot();
  loadPeople();
  if (scope.type === 'topic') loadTopicBest(scope.value);
}

async function loadTopicBest(topicId) {
  const res = await fetch(`/api/circle/topic/${topicId}/best?limit=3`, {credentials: 'include'});
  if (redirectIfUnauthorized(res)) return;
  if (!res.ok) return;
  state.topicBest = await res.json();
  if (state.scope && state.scope.type === 'topic' && state.scope.value === topicId) renderBody();
}

function clearScope() {
  state.scope = null; state.selected = null; state.ask = null; state.topicBest = null;
  renderRoot();
}

function setView(v) { state.view = v; renderBody(); }
function setSort(s) { state.sort = s; loadPeople(); }

let searchDebounce = null;
function onSearchInput(q) {
  clearTimeout(searchDebounce);
  searchDebounce = setTimeout(async () => {
    const res = await fetch(`/api/circle/search?q=${encodeURIComponent(q)}`, {credentials: 'include'});
    if (redirectIfUnauthorized(res)) return;
    const data = await res.json();
    renderSuggestions(data.groups);
  }, 150);
}
function onSearchFocus() {
  if (!document.getElementById('ciSearchInput').value) onSearchInput('');
}
function hideSuggestions() { const el = document.getElementById('ciSug'); if (el) el.innerHTML = ''; }

function renderSuggestions(groups) {
  const el = document.getElementById('ciSug');
  if (!el) return;
  if (!groups.length) { el.innerHTML = `<div class="ci-sug"><div class="ci-sug-title" style="color:#6b7681">No matches. Try a name, a topic or a group.</div></div>`; return; }
  const body = groups.map(g => `
    <div class="ci-sug-title">${escapeHtml(g.title)}</div>
    ${g.items.map(it => `
      <button class="ci-sug-item" onmousedown="event.preventDefault();pickSuggestion(${JSON.stringify(it).replace(/"/g, '&quot;')})">
        <span class="ci-sug-icon">${escapeHtml((it.label || '?').charAt(0))}</span>
        <span style="flex:1;min-width:0"><span class="ci-sug-label">${escapeHtml(it.label)}</span><span class="ci-sug-sub">${escapeHtml(it.sub || '')}</span></span>
      </button>`).join('')}
  `).join('');
  el.innerHTML = `<div class="ci-sug">${body}</div>`;
}

function pickSuggestion(item) {
  if (item.type === 'person') { openPerson(item.value); hideSuggestions(); document.getElementById('ciSearchInput').value = ''; return; }
  if (item.type === 'topic') { setScope({type: 'topic', value: item.value, label: item.label}); return; }
  if (item.type === 'group') { setScope({type: 'circle', value: item.value, label: item.label}); return; }
  if (item.type === 'filter') { setScope({type: 'filter', value: item.value, label: item.label}); return; }
}

function onSearchKey(e) {
  if (e.key !== 'Enter') return;
  const q = e.target.value.trim();
  if (!q) return;
  e.preventDefault();
  askQuestion(q);
}

async function askQuestion(question) {
  hideSuggestions();
  const res = await fetch('/api/circle/ask', {
    method: 'POST', credentials: 'include', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({question}),
  });
  if (redirectIfUnauthorized(res)) return;
  const data = await res.json();
  state.scope = null; state.selected = null;
  state.ask = {question, ...data};
  renderRoot();
}

function askPanelHtml(ask) {
  if (!ask.matched || !ask.results.length) {
    return `<div class="ci-empty">Nothing in your network matches "${escapeHtml(ask.question)}" yet.</div>`;
  }
  const rows = ask.results.map(r => `
    <button class="ci-ask-row" data-person="${r.id}">
      <span class="ci-rank">${r.rank}</span>
      <span><span style="display:block;font-size:14.5px;font-weight:700;color:#0f2436">${escapeHtml(r.name)}</span><span style="display:block;font-size:12px;color:#6b7681">${escapeHtml(r.line)}</span></span>
    </button>`).join('');
  return `
    <div class="ci-ask-panel">
      <span style="font-size:13.5px;color:#6b7681">Best people to ask about <b style="color:#0f2436">${escapeHtml(ask.topics.join(', '))}</b></span>
      ${rows}
    </div>`;
}
function attachAskHandlers() {
  document.querySelectorAll('.ci-ask-row').forEach(btn => {
    btn.addEventListener('click', () => openPerson(btn.dataset.person));
  });
}

async function openPerson(id) {
  const res = await fetch(`/api/circle/person/${id}`, {credentials: 'include'});
  if (redirectIfUnauthorized(res)) return;
  if (!res.ok) return;
  state.selected = await res.json();
  state.openTopic = null;
  if (state.ask) {
    const existing = document.getElementById('ciAskPanelWrap');
    if (existing) existing.remove();
    document.getElementById('ciBody').insertAdjacentHTML('beforeend',
      `<div class="ci-cols" id="ciAskPanelWrap" style="margin-top:16px"><div class="ci-panel" id="ciPanel">${personPanelHtml(state.selected)}</div></div>`);
    return;
  }
  renderBody();
}

function signalBar(sig) {
  return `<span style="font-size:12px;color:#6b7681">${escapeHtml(sig.label)}</span>
    <span class="ci-bar-track"><span class="ci-bar-fill" style="width:${Math.round(sig.value*100)}%;background:#0f2436;opacity:.55"></span></span>
    <span style="font-size:12px;font-weight:600;color:#0f2436">${sig.value}</span>`;
}

function evidenceRow(v) {
  const bar = v.strength === 'strong' ? '#4a7610' : v.strength === 'medium' ? '#8cbf26' : '#c9d3b8';
  return `<div class="ci-ev"><span class="ci-ev-bar" style="background:${bar}"></span>
    <span style="flex:1;min-width:0"><span style="display:block;font-size:13px;line-height:1.45;color:#0f2436">&ldquo;${escapeHtml(v.text)}&rdquo;</span>
    <span style="display:block;margin-top:3px;font-size:11.5px;color:#6b7681">${escapeHtml(v.source_type)} · ${escapeHtml(v.occurred_at)} · ${escapeHtml(v.evidence_type)}</span></span></div>`;
}

function expertiseRowHtml(p, x) {
  const open = state.openTopic === x.topic_id;
  const km = kindStyle(x.kind);
  return `
    <div class="ci-exp-row">
      <button class="ci-exp-head" onclick="toggleTopic('${x.topic_id}')">
        <span style="display:flex;align-items:center;gap:8px">
          <span style="flex:1;min-width:0;font-size:14.5px;font-weight:700;color:${x.disputed ? '#9aa3a9' : '#0f2436'};text-decoration:${x.disputed ? 'line-through' : 'none'}">${escapeHtml(x.topic)}</span>
          <span style="font-size:14px;font-weight:700;color:#0f2436">${x.disputed ? '—' : x.score}</span>
        </span>
        <span style="display:flex;align-items:center;gap:8px">
          <span class="ci-chip" style="background:${km.bg};color:${km.fg}">${escapeHtml(x.kind)}</span>
        </span>
      </button>
      ${open ? `
      <div class="ci-exp-body">
        <div class="ci-signal-grid">${x.signals.map(signalBar).join('')}</div>
        ${x.claim ? `<div style="background:#f7f6f2;border-radius:10px;padding:9px 11px;font-size:12.5px;line-height:1.4;color:#0f2436"><span style="color:#6b7681">Claim</span> ${escapeHtml(x.claim)} <span style="color:#6b7681">· confidence</span> <b>${x.confidence}</b></div>` : ''}
        <div style="display:flex;flex-direction:column;gap:9px">${x.evidence.map(evidenceRow).join('')}</div>
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px">
          <span style="font-size:12px;color:#6b7681">Showing ${x.evidence.length} of ${x.evidence_count} pieces of evidence</span>
          <button class="btn" onclick="toggleDispute('${p.id}','${x.topic_id}',${!x.disputed})">${x.disputed ? 'Restore' : 'Not accurate'}</button>
        </div>
      </div>` : ''}
    </div>`;
}

function circleOptionsHtml(p) {
  return ALL_CIRCLES.map(key => `
    <button class="btn" style="${p.circle === key ? `background:${CIRCLE_COLORS[key]};color:#fff` : ''}" onclick="setCircle('${p.id}','${key}')">${escapeHtml({family:'Family',friends:'Friends',work:'Work',hood:'Neighborhood',community:'Community'}[key])}</button>
  `).join('');
}

function personPanelHtml(p) {
  return `
    <div class="ci-panel-head">
      ${avatarHtml(p, 48)}
      <span style="flex:1;min-width:0">
        <span style="display:block;font-size:18px;font-weight:700;color:#0f2436">${escapeHtml(p.name)}</span>
        <span style="display:block;margin-top:2px;font-size:13px;color:#6b7681">${escapeHtml(p.role)}</span>
        <span style="display:block;margin-top:4px;font-size:12.5px;font-weight:600;color:${p.dormant ? '#b3261e' : '#4a7610'}">${p.dormant ? 'No contact in 6+ months' : (p.on_wi ? 'On Wi · ' : '') + 'Last talked ' + p.last_contact.toLowerCase()}</span>
      </span>
      <button onclick="closePanel()" style="background:none;border:none;font-size:18px;color:#6b7681;cursor:pointer">&times;</button>
    </div>
    <div class="ci-panel-body">
      <div>
        <span style="font-size:12px;font-weight:700;letter-spacing:.4px;color:#6b7681">GROUP</span>
        <div style="margin-top:6px;display:flex;align-items:center;gap:8px">
          <span class="ci-chip" style="background:${CIRCLE_TINTS[p.circle]};color:${CIRCLE_COLORS[p.circle]}">${escapeHtml(p.circle_label)}</span>
          <span style="font-size:12px;color:#9aa3a9">${escapeHtml(p.circle_source)}</span>
        </div>
        <div style="margin-top:8px;display:flex;flex-wrap:wrap;gap:6px">${circleOptionsHtml(p)}</div>
      </div>
      <div>
        <div style="display:flex;align-items:baseline;justify-content:space-between">
          <span style="font-size:12px;font-weight:700;letter-spacing:.4px;color:#6b7681">RELATIONSHIP</span>
          <span style="font-size:13px;font-weight:700;color:#0f2436">${p.tie_label} · ${p.tie}</span>
        </div>
        <div class="ci-bar-track" style="margin-top:7px;height:6px"><span class="ci-bar-fill" style="width:${Math.round(p.tie*100)}%;background:${CIRCLE_COLORS[p.circle]}"></span></div>
        <div style="margin-top:9px;display:grid;grid-template-columns:auto 1fr;gap:4px 12px;font-size:13px">
          <span style="color:#6b7681">Last talked</span><span style="color:#0f2436">${escapeHtml(p.last_contact)}</span>
          <span style="color:#6b7681">Channels</span><span style="color:#0f2436">${escapeHtml(p.channels || 'Unknown')}</span>
        </div>
      </div>
      <div>
        <span style="font-size:12px;font-weight:700;letter-spacing:.4px;color:#6b7681">EXPERTISE</span>
        ${!p.topics.length ? '<div style="padding:8px 0;font-size:13px;color:#6b7681">Nothing yet.</div>' : p.topics.map(x => expertiseRowHtml(p, x)).join('')}
      </div>
      ${p.knows.length ? `
      <div style="border-top:1px solid rgba(15,36,54,.07);padding-top:14px">
        <span style="font-size:12px;font-weight:700;letter-spacing:.4px;color:#6b7681">ALSO KNOWS</span>
        <div style="margin-top:8px;display:flex;flex-wrap:wrap;gap:6px">
          ${p.knows.map(k => `<button class="ci-chip" style="background:#f7f6f2;cursor:pointer;border:none" onclick="openPerson('${k.id}')"><span style="width:18px;height:18px;border-radius:50%;background:${CIRCLE_COLORS[k.circle]};color:#fff;font-size:10px;display:inline-flex;align-items:center;justify-content:center;margin-right:4px">${escapeHtml(k.initial)}</span>${escapeHtml(k.name)}</button>`).join('')}
        </div>
      </div>` : ''}
    </div>`;
}

function toggleTopic(topicId) {
  state.openTopic = state.openTopic === topicId ? null : topicId;
  reRenderPanel();
}

function closePanel() { state.selected = null; renderBody(); }

async function setCircle(personId, circle) {
  const res = await fetch(`/api/circle/person/${personId}/circle`, {
    method: 'POST', credentials: 'include', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({circle}),
  });
  if (redirectIfUnauthorized(res)) return;
  if (!res.ok) return;
  state.selected = await res.json();
  reRenderPanel();
  if (state.scope) loadPeople();
  if (state.overview) loadOverview();
}

async function toggleDispute(personId, topicId, disputed) {
  const res = await fetch(`/api/circle/person/${personId}/topic/${topicId}/dispute`, {
    method: 'POST', credentials: 'include', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({disputed}),
  });
  if (redirectIfUnauthorized(res)) return;
  if (!res.ok) return;
  state.selected = await res.json();
  reRenderPanel();
}

function reRenderPanel() {
  const panel = document.getElementById('ciPanel');
  if (panel) { panel.innerHTML = personPanelHtml(state.selected); return; }
  renderBody();
}

loadMe();
loadOverview();
"""
    return _app_page("Circle", body, script, extra_head=_CIRCLE_STYLE)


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
    <div>
      <span class="page-title">Invite people</span>
      <span class="page-sub">Share your link - anyone who has it can join, for as long as Wi has room.</span>
    </div>
    <div class="section">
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


_USAGE_STYLE = """
<style>
  #content { gap: 22px; }
  .us-cols { display: flex; flex-wrap: nowrap; align-items: flex-start; gap: 20px; }
  .us-main { flex: 1 1 0; min-width: 0; display: flex; flex-direction: column; gap: 16px; }
  .us-panel { flex: 0 0 320px; width: 320px; max-width: 320px; display: flex; flex-direction: column; gap: 14px;
    position: sticky; top: 4px; }
  @media (max-width: 760px) {
    .us-cols { flex-wrap: wrap; }
    .us-panel { flex: 1 1 100%; width: 100%; max-width: 100%; position: static; order: -1; }
  }

  .us-card { background: #fff; border: 1px solid rgba(15,36,54,.1); border-radius: 16px; padding: 18px; }
  .us-hero { background: linear-gradient(150deg,#f2f6ea,#eef4ef); border: 1px solid rgba(91,143,19,.2);
    border-radius: 16px; padding: 20px; }
  .us-hero-label { font-size: 11px; font-weight: 700; letter-spacing: .5px; color: #4a7610; text-transform: uppercase; }
  .us-hero-balance { margin-top: 5px; font-size: 24px; font-weight: 800; color: #0f2436; font-variant-numeric: tabular-nums; }
  .us-meter-track { position: relative; margin-top: 14px; width: 100%; height: 12px; border-radius: 7px; overflow: hidden; }
  .us-meter-fill { height: 100%; border-radius: 7px; }
  .us-meter-tick { position: absolute; top: -3px; bottom: -3px; width: 2px; background: #0f2436; opacity: .25; }
  .us-meter-caption { margin-top: 8px; font-size: 12px; color: #6b7681; }
  .us-hero-actions { margin-top: 16px; display: flex; gap: 8px; }
  .us-hero-actions .btn, .us-hero-actions .btn-primary { flex: 1; text-align: center; padding: 10px 0; }

  .us-refill-row { display: flex; align-items: center; gap: 12px; cursor: pointer; background: none; border: none;
    width: 100%; text-align: left; font-family: inherit; padding: 0; }
  .us-refill-icon { flex: none; width: 34px; height: 34px; border-radius: 10px; background: #eef7ee;
    display: flex; align-items: center; justify-content: center; }
  .us-refill-title { display: flex; align-items: center; gap: 7px; font-size: 13.5px; font-weight: 700; color: #0f2436; }
  .us-refill-sub { margin-top: 2px; font-size: 12px; color: #8a949c; }

  .us-stats { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 10px; }
  .us-stat { background: #fff; border: 1px solid rgba(15,36,54,.1); border-radius: 14px; padding: 12px 14px; }
  .us-stat-label { font-size: 11px; color: #8a949c; }
  .us-stat-value { margin-top: 3px; font-size: 15px; font-weight: 700; color: #0f2436; font-variant-numeric: tabular-nums; }

  .us-filters { display: flex; flex-wrap: wrap; gap: 8px; }
  .us-filter-chip { display: inline-flex; align-items: center; gap: 6px; background: #fff;
    border: 1px solid rgba(15,36,54,.14); border-radius: 999px; padding: 7px 13px; font-size: 12.5px;
    font-weight: 600; color: #0f2436; font-family: inherit; }
  .us-filter-btn { cursor: pointer; }
  .us-filter-btn:hover { border-color: rgba(15,36,54,.3); }
  .us-filter-wrap { position: relative; }
  .us-dropdown { position: absolute; top: calc(100% + 6px); left: 0; z-index: 12; min-width: 210px;
    background: #fff; border: 1px solid rgba(15,36,54,.12); border-radius: 14px;
    box-shadow: 0 14px 32px rgba(15,36,54,.16); padding: 6px; display: none; }
  .us-dropdown.open { display: block; }
  .us-dropdown-item { width: 100%; display: flex; align-items: center; gap: 9px; background: none; border: none;
    border-radius: 9px; padding: 9px 10px; font-family: inherit; font-size: 13px; font-weight: 600; color: #0f2436;
    cursor: pointer; text-align: left; }
  .us-dropdown-item:hover { background: #f7f6f2; }
  .us-dropdown-item.selected { background: #eef7ee; color: #41780d; }
  .us-dropdown-dot { flex: none; width: 8px; height: 8px; border-radius: 50%; }

  .us-card-title { font-size: 15px; font-weight: 600; color: #0f2436; font-family: 'Source Serif 4', Georgia, serif; }
  .us-card-headrow { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; }
  .us-trend-caption { margin-top: 3px; font-size: 13px; color: #8a949c; min-height: 16px; }
  .us-bars { margin-top: 16px; display: flex; align-items: flex-end; gap: 3px; height: 90px; }
  .us-bar-col { flex: 1; height: 100%; display: flex; align-items: flex-end; position: relative; cursor: pointer; }
  .us-bar { width: 100%; min-height: 3px; border-radius: 3px 3px 0 0; background: #5b8f13; transition: opacity .1s; }
  .us-bar-maxlabel { position: absolute; top: -17px; left: 50%; transform: translateX(-50%); font-size: 11px;
    font-weight: 700; color: #0f2436; white-space: nowrap; }
  .us-bars-axis { display: flex; justify-content: space-between; margin-top: 8px; font-size: 11px; color: #a7b0b7; }
  .us-trend-footer { margin-top: 16px; display: flex; gap: 22px; flex-wrap: wrap; }
  .us-trend-stat-label { font-size: 11px; color: #8a949c; }
  .us-trend-stat-value { margin-top: 2px; font-size: 13.5px; font-weight: 700; color: #0f2436; }

  .us-activity-row { display: flex; align-items: center; gap: 13px; padding: 13px 0; border-top: 1px solid rgba(15,36,54,.07); }
  .us-activity-row:first-of-type { border-top: none; }
  .us-act-icon { flex: none; width: 34px; height: 34px; border-radius: 10px; display: flex; align-items: center; justify-content: center; }
  .us-act-name { font-size: 13.5px; font-weight: 700; color: #0f2436; }
  .us-act-sub { margin-top: 2px; font-size: 12px; color: #8a949c; }
  .us-act-total { flex: none; font-size: 13.5px; font-weight: 700; color: #0f2436; font-variant-numeric: tabular-nums; }
  .us-activity-total { display: flex; align-items: center; justify-content: space-between; padding-top: 13px;
    border-top: 1.5px solid rgba(15,36,54,.12); font-size: 13px; }

  .us-today-row { display: flex; align-items: flex-start; gap: 12px; padding: 12px 0; border-top: 1px solid rgba(15,36,54,.07); }
  .us-today-row:first-of-type { border-top: none; }
  .us-today-icon { flex: none; width: 30px; height: 30px; border-radius: 9px; display: flex; align-items: center;
    justify-content: center; margin-top: 1px; }
  .us-today-time { font-size: 11px; font-weight: 700; color: #a7b0b7; }
  .us-today-activity { margin-left: 7px; font-size: 13.5px; font-weight: 700; color: #0f2436; }
  .us-today-desc { margin-top: 2px; font-size: 13px; color: #6b7681; font-style: italic; }
  .us-today-cost { flex: none; font-size: 13.5px; font-weight: 700; color: #0f2436; }

  .us-modal-overlay { position: fixed; inset: 0; z-index: 30; background: rgba(15,36,54,.42);
    display: none; align-items: center; justify-content: center; padding: 20px; }
  .us-modal-overlay.open { display: flex; }
  .us-modal { width: 100%; max-width: 380px; background: #fff; border-radius: 18px; padding: 22px;
    box-shadow: 0 24px 60px rgba(15,36,54,.26); }
  .us-modal-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 4px; }
  .us-modal-title { font-size: 15px; font-weight: 700; color: #0f2436; }
  .us-modal-close { background: none; border: none; cursor: pointer; padding: 4px; color: #8a949c; }
  .us-modal-sub { font-size: 13px; color: #8a949c; }
  .us-amount-row { display: flex; gap: 8px; margin: 16px 0; }
  .us-amount-btn { flex: 1; border-radius: 12px; padding: 12px 0; font-family: inherit; font-size: 13.5px;
    font-weight: 700; cursor: pointer; background: #fff; border: 1.5px solid rgba(15,36,54,.14); color: #0f2436; }
  .us-amount-btn.selected { background: #eef7ee; border-color: #5b8f13; color: #41780d; }
  .us-pay-row { display: flex; align-items: center; gap: 10px; background: #f7f6f2; border-radius: 12px;
    padding: 11px 13px; font-size: 13.5px; }
  .us-settings-row { display: flex; align-items: center; justify-content: space-between; padding: 12px 0;
    border-top: 1px solid rgba(15,36,54,.07); font-size: 13.5px; }
  .us-settings-row:first-of-type { border-top: none; }
</style>
"""


def render_usage_page() -> str:
    """Usage &amp; credits - GET /api/usage (mockup data, see api/usage.py)
    rendered as a balance/meter panel plus a usage-trend chart and two
    itemized breakdowns, all reconciled to the same totals (the breakdown
    rows sum to month_total, today_activity sums to today_total) so the
    "see exactly where your credits go" promise on the page actually holds
    up arithmetically. The balance is only shown here, on this page - the
    sidebar deliberately carries no balance indicator.
    """
    body = f"""
<div class="app-shell">
  {_sidebar("usage")}
  <div class="phone">
    <button class="hamburger" onclick="toggleDrawer()"><span></span><span></span><span></span></button>
    <div class="content" id="content">
      <div class="center-page">Loading&hellip;</div>
    </div>
  </div>
</div>
{_drawer("usage")}

<div class="us-modal-overlay" id="topUpModal">
  <div class="us-modal">
    <div class="us-modal-head">
      <span class="us-modal-title">Add credits</span>
      <button class="us-modal-close" onclick="closeModal('topUpModal')" aria-label="Close">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none"><path d="M6 6l12 12M18 6L6 18" stroke="currentColor" stroke-width="2" stroke-linecap="round"></path></svg>
      </button>
    </div>
    <div class="us-modal-sub">Choose an amount or enter your own.</div>
    <div class="us-amount-row" id="topUpAmounts"></div>
    <div class="us-pay-row">
      <svg width="22" height="15" viewBox="0 0 24 16" fill="none"><rect x="1" y="1" width="22" height="14" rx="2.5" stroke="#5f6b74" stroke-width="1.6"></rect><path d="M1 5.5h22" stroke="#5f6b74" stroke-width="1.6"></path></svg>
      <span style="flex:1;font-weight:600;color:#0f2436">&bull;&bull;&bull;&bull; 4242</span>
      <span style="color:#8a949c;font-weight:600">Change</span>
    </div>
    <button class="btn-primary" id="topUpConfirm" style="width:100%;margin-top:6px" onclick="closeModal('topUpModal')">Add $10 in credits</button>
  </div>
</div>

<div class="us-modal-overlay" id="refillModal">
  <div class="us-modal">
    <div class="us-modal-head">
      <span class="us-modal-title">Auto-refill</span>
      <button class="us-modal-close" onclick="closeModal('refillModal')" aria-label="Close">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none"><path d="M6 6l12 12M18 6L6 18" stroke="currentColor" stroke-width="2" stroke-linecap="round"></path></svg>
      </button>
    </div>
    <div class="us-settings-row">
      <span style="font-weight:600;color:#0f2436">Auto-refill</span>
      <label class="switch"><input type="checkbox" checked disabled><span class="switch-track"></span></label>
    </div>
    <div class="us-settings-row"><span style="color:#0f2436;font-weight:600">Refill amount</span><span id="refillAmountVal" style="color:#6b7681;font-weight:600"></span></div>
    <div class="us-settings-row"><span style="color:#0f2436;font-weight:600">Trigger balance</span><span id="refillTriggerVal" style="color:#6b7681;font-weight:600"></span></div>
    <div class="us-settings-row"><span style="color:#0f2436;font-weight:600">Payment method</span><span id="refillCardVal" style="color:#6b7681;font-weight:600"></span></div>
    <button class="btn-primary" style="width:100%;margin-top:14px" onclick="closeModal('refillModal')">Done</button>
  </div>
</div>
"""
    script = _DRAWER_SCRIPT + r"""
let topUpAmount = 10;
let topUpCustom = false;
let latestUsage = null;
let activityFilter = 'all';

function toggleActivityMenu() {
  const menu = document.getElementById('activityFilterMenu');
  if (menu) menu.classList.toggle('open');
}
function closeActivityMenu() {
  const menu = document.getElementById('activityFilterMenu');
  if (menu) menu.classList.remove('open');
}
function pickActivityFilter(key) {
  activityFilter = key;
  if (latestUsage) render(latestUsage);
}
document.addEventListener('click', closeActivityMenu);

async function loadUsage() {
  const meRes = await fetch('/api/me', {credentials: 'include'});
  if (meRes.status === 401) { location.href = '/login'; return; }
  const me = await meRes.json();
  renderSidebarFooter(me.name, me.phone_number, me.avatar_url);

  const res = await fetch('/api/usage', {credentials: 'include'});
  const usage = await res.json();
  latestUsage = usage;
  render(usage);
  renderTopUpAmounts();
  document.getElementById('refillAmountVal').textContent = `$${usage.auto_refill_amount.toFixed(2)}`;
  document.getElementById('refillTriggerVal').textContent = `Below $${usage.auto_refill_trigger.toFixed(2)}`;
  document.getElementById('refillCardVal').textContent = `•••• ${usage.payment_method_last4}`;
}

const CATS = {
  query:    {color: '#5b8f13', bg: '#eaf3d6'},
  brief:    {color: '#2d6fdb', bg: '#dfeaf7'},
  custom:   {color: '#e0a400', bg: '#fff5d6'},
  find:     {color: '#7d3fc0', bg: '#ede0f5'},
  research: {color: '#0e8c79', bg: '#dceceb'},
  other:    {color: '#7d818a', bg: '#eceeec'},
};
const ICONS = {
  query: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none"><path d="M4 6.5A2.5 2.5 0 016.5 4h8A2.5 2.5 0 0117 6.5v4A2.5 2.5 0 0114.5 13H9l-3.5 3v-3H6.5A2.5 2.5 0 014 10.5v-4z" stroke="{c}" stroke-width="1.8" stroke-linejoin="round"></path></svg>',
  brief: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none"><path d="M7 3.5h7l4 4V19a1.5 1.5 0 01-1.5 1.5h-9A1.5 1.5 0 016 19V5A1.5 1.5 0 017 3.5z" stroke="{c}" stroke-width="1.7" stroke-linejoin="round"></path><path d="M9.5 12h6M9.5 15.5h4" stroke="{c}" stroke-width="1.5" stroke-linecap="round"></path></svg>',
  custom: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none"><line x1="4" y1="7.5" x2="20" y2="7.5" stroke="{c}" stroke-width="1.7" stroke-linecap="round"></line><circle cx="15" cy="7.5" r="2.2" fill="#fff" stroke="{c}" stroke-width="1.7"></circle><line x1="4" y1="15.5" x2="20" y2="15.5" stroke="{c}" stroke-width="1.7" stroke-linecap="round"></line><circle cx="9" cy="15.5" r="2.2" fill="#fff" stroke="{c}" stroke-width="1.7"></circle></svg>',
  find: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none"><path d="M12 3l1.6 4.4L18 9l-4.4 1.6L12 15l-1.6-4.4L6 9l4.4-1.6L12 3z" fill="{c}"></path></svg>',
  research: '<svg width="17" height="17" viewBox="0 0 24 24" fill="none"><path d="M12 4l8 4.5-8 4.5-8-4.5L12 4z" stroke="{c}" stroke-width="1.6" stroke-linejoin="round"></path><path d="M4 13l8 4.5 8-4.5" stroke="{c}" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round"></path></svg>',
  other: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none"><circle cx="6" cy="12" r="1.8" fill="{c}"></circle><circle cx="12" cy="12" r="1.8" fill="{c}"></circle><circle cx="18" cy="12" r="1.8" fill="{c}"></circle></svg>',
};
function iconFor(key) {
  const cat = CATS[key] || CATS.other;
  return (ICONS[key] || ICONS.other).split('{c}').join(cat.color);
}

function meterColor(balance, trigger) {
  if (balance >= trigger * 1.2) return '#5b8f13';
  if (balance >= trigger) return '#e0a400';
  return '#d64545';
}
function meterTrack(color) {
  return color === '#5b8f13' ? '#dce8c4' : (color === '#e0a400' ? '#f5e3b0' : '#f5c9c9');
}

function showDay(el) {
  const day = el.dataset.day, amount = el.dataset.amount;
  const cap = document.getElementById('trendCaption');
  if (cap) cap.textContent = `Sep ${day} · $${Number(amount).toFixed(2)}`;
  document.querySelectorAll('.us-bar-col').forEach(c => {
    c.querySelector('.us-bar').style.opacity = (c === el) ? '1' : '.5';
  });
}
function clearDayHover() {
  const cap = document.getElementById('trendCaption');
  if (cap) cap.textContent = 'Daily spend · last 29 days';
  document.querySelectorAll('.us-bar').forEach(b => { b.style.opacity = '1'; });
}

function pickTopUp(amount) { topUpAmount = amount; topUpCustom = false; renderTopUpAmounts(); }
function pickTopUpCustom() { topUpCustom = true; renderTopUpAmounts(); }

function renderTopUpAmounts() {
  const el = document.getElementById('topUpAmounts');
  if (!el) return;
  const options = [5, 10, 25].map(n => {
    const selected = !topUpCustom && topUpAmount === n;
    return `<button class="us-amount-btn${selected ? ' selected' : ''}" onclick="pickTopUp(${n})">$${n}</button>`;
  }).join('');
  const customSelected = topUpCustom ? ' selected' : '';
  el.innerHTML = options + `<button class="us-amount-btn${customSelected}" onclick="pickTopUpCustom()">Custom</button>`;
  const confirm = document.getElementById('topUpConfirm');
  if (confirm) confirm.textContent = topUpCustom ? 'Enter a custom amount' : `Add $${topUpAmount} in credits`;
}

function openModal(id) { document.getElementById(id).classList.add('open'); }
function closeModal(id) { document.getElementById(id).classList.remove('open'); }

function render(u) {
  const el = document.getElementById('content');
  const meterColorVal = meterColor(u.balance, u.auto_refill_trigger);
  const trackVal = meterTrack(meterColorVal);
  const scaleMax = 15;
  const pct = Math.max(0, Math.min(u.balance / scaleMax, 1) * 100);
  const triggerPct = Math.max(0, Math.min(u.auto_refill_trigger / scaleMax, 1) * 100);

  const maxDay = Math.max(...u.daily_spend.map(d => d.amount));
  const bars = u.daily_spend.map(d => {
    const heightPct = Math.max((d.amount / maxDay) * 100, 6);
    const isMax = d.amount === maxDay;
    return `
      <div class="us-bar-col" data-day="${d.day}" data-amount="${d.amount}" onmouseenter="showDay(this)">
        ${isMax ? `<span class="us-bar-maxlabel">$${d.amount.toFixed(2)}</span>` : ''}
        <div class="us-bar" style="height:${heightPct}%"></div>
      </div>`;
  }).join('');

  const highestDay = u.daily_spend.find(d => d.amount === maxDay);
  const avgDay = u.daily_spend.reduce((s, d) => s + d.amount, 0) / u.daily_spend.length;
  const projected = avgDay * 30;

  const activityFilterRow = u.activity_breakdown.find(r => r.key === activityFilter);
  const activityFilterLabel = activityFilterRow ? activityFilterRow.name : 'All activities';
  const filteredActivity = activityFilter === 'all'
    ? u.activity_breakdown
    : u.activity_breakdown.filter(r => r.key === activityFilter);
  const filteredToday = activityFilter === 'all'
    ? u.today_activity
    : u.today_activity.filter(t => t.key === activityFilter);
  const filteredActivityCount = filteredActivity.reduce((s, r) => s + r.count, 0);
  const filteredActivityTotal = filteredActivity.reduce((s, r) => s + r.total, 0);
  const filteredTodayTotal = filteredToday.reduce((s, t) => s + t.cost, 0);

  const activityMenuItems = [{key: 'all', name: 'All activities'}, ...u.activity_breakdown].map(row => {
    const cat = row.key === 'all' ? null : (CATS[row.key] || CATS.other);
    const selected = activityFilter === row.key ? ' selected' : '';
    const dotColor = cat ? cat.color : '#0f2436';
    return `
      <button class="us-dropdown-item${selected}" onclick="pickActivityFilter('${row.key}')">
        <span class="us-dropdown-dot" style="background:${dotColor}"></span>${escapeHtml(row.name)}
      </button>`;
  }).join('');

  const activityRows = filteredActivity.map(row => {
    const cat = CATS[row.key] || CATS.other;
    return `
      <div class="us-activity-row">
        <span class="us-act-icon" style="background:${cat.bg}">${iconFor(row.key)}</span>
        <span style="flex:1;min-width:0">
          <div class="us-act-name">${escapeHtml(row.name)}</div>
          <div class="us-act-sub">$${row.unit_price.toFixed(2)} / use &middot; ${row.count} uses</div>
        </span>
        <span class="us-act-total">$${row.total.toFixed(2)}</span>
      </div>`;
  }).join('');

  const todayRows = filteredToday.length ? filteredToday.map(t => {
    const cat = CATS[t.key] || CATS.other;
    return `
      <div class="us-today-row">
        <span class="us-today-icon" style="background:${cat.bg}">${iconFor(t.key)}</span>
        <span style="flex:1;min-width:0">
          <span class="us-today-time">${escapeHtml(t.time)}</span><span class="us-today-activity">${escapeHtml(t.activity)}</span>
          <div class="us-today-desc">&ldquo;${escapeHtml(t.description)}&rdquo;</div>
        </span>
        <span class="us-today-cost">$${t.cost.toFixed(2)}</span>
      </div>`;
  }).join('') : '<div style="padding:14px 0;font-size:13px;color:#8a949c">No activity in this category today.</div>';

  el.innerHTML = `
    <div>
      <span class="page-title">Usage &amp; credits</span>
      <span class="page-sub">Exactly where your Wi credits go - updated as you use Wi.</span>
    </div>
    <div class="us-cols">
      <div class="us-main">
        <div class="us-filters">
          <span class="us-filter-chip">
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none"><rect x="3" y="5" width="18" height="16" rx="2.5" stroke="#5f6b74" stroke-width="1.8"></rect><path d="M3 9.5h18M8 3v4M16 3v4" stroke="#5f6b74" stroke-width="1.8" stroke-linecap="round"></path></svg>
            Sep 1 &ndash; Sep 29
          </span>
          <div class="us-filter-wrap">
            <button class="us-filter-chip us-filter-btn" onclick="event.stopPropagation();toggleActivityMenu()">
              ${escapeHtml(activityFilterLabel)}
              <svg width="11" height="8" viewBox="0 0 12 8" fill="none"><path d="M1 1.5L6 6.5L11 1.5" stroke="#8a949c" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"></path></svg>
            </button>
            <div class="us-dropdown" id="activityFilterMenu" onclick="event.stopPropagation()">${activityMenuItems}</div>
          </div>
        </div>

        <div class="us-card">
          <div class="us-card-headrow">
            <span class="us-card-title">Usage trend</span>
            <span style="font-size:11px;color:#8a949c;font-weight:600">Daily</span>
          </div>
          <div class="us-trend-caption" id="trendCaption">Daily spend &middot; last 29 days</div>
          <div class="us-bars" onmouseleave="clearDayHover()">${bars}</div>
          <div class="us-bars-axis"><span>Sep 1</span><span>Sep 29</span></div>
          <div class="us-trend-footer">
            <div><div class="us-trend-stat-label">Average / day</div><div class="us-trend-stat-value">$${avgDay.toFixed(2)}</div></div>
            <div><div class="us-trend-stat-label">Highest day</div><div class="us-trend-stat-value">Sep ${highestDay.day} &middot; $${highestDay.amount.toFixed(2)}</div></div>
            <div><div class="us-trend-stat-label">Projected / month</div><div class="us-trend-stat-value">~$${projected.toFixed(2)}</div></div>
          </div>
        </div>

        <div class="us-card">
          <span class="us-card-title">Usage by activity</span>
          ${activityRows}
          <div class="us-activity-total">
            <span style="color:#6b7681;font-weight:700">Total &middot; ${filteredActivityCount} activities</span>
            <span style="font-weight:800;color:#0f2436">$${filteredActivityTotal.toFixed(2)}</span>
          </div>
        </div>

        <div class="us-card">
          <div class="us-card-headrow">
            <span class="us-card-title">Today's activity</span>
            <span style="font-size:12.5px;color:#8a949c;font-weight:700">$${filteredTodayTotal.toFixed(2)}</span>
          </div>
          ${todayRows}
        </div>
      </div>

      <div class="us-panel">
        <div class="us-hero">
          <div class="us-hero-label">Remaining Wi credits</div>
          <div class="us-hero-balance">$${u.balance.toFixed(2)}</div>
          <div class="us-meter-track" style="background:${trackVal}">
            <div class="us-meter-fill" style="width:${pct}%;background:${meterColorVal}"></div>
            <div class="us-meter-tick" style="left:${triggerPct}%"></div>
          </div>
          <div class="us-meter-caption">Auto-refill adds $${u.auto_refill_amount.toFixed(2)} when your balance drops below $${u.auto_refill_trigger.toFixed(2)}</div>
          <div class="us-hero-actions">
            <button class="btn-primary" onclick="openModal('topUpModal')">+ Top up credits</button>
            <button class="btn" onclick="openModal('refillModal')">Manage auto-refill</button>
          </div>
        </div>

        <div class="us-card">
          <button class="us-refill-row" onclick="openModal('refillModal')">
            <span class="us-refill-icon">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none"><path d="M4 12a8 8 0 0113.6-5.7M20 5v5h-5M20 12a8 8 0 01-13.6 5.7M4 19v-5h5" stroke="#5b8f13" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"></path></svg>
            </span>
            <span style="flex:1;min-width:0">
              <span class="us-refill-title">Auto-refill <span class="pill ok">ON</span></span>
              <div class="us-refill-sub">Adds $${u.auto_refill_amount.toFixed(2)} below $${u.auto_refill_trigger.toFixed(2)} &middot; card &bull;&bull;&bull;&bull; ${u.payment_method_last4}</div>
            </span>
            <span class="chevron">&rsaquo;</span>
          </button>
        </div>

        <div class="us-stats">
          <div class="us-stat"><div class="us-stat-label">Today</div><div class="us-stat-value">$${u.today_total.toFixed(2)}</div></div>
          <div class="us-stat"><div class="us-stat-label">Last 7 days</div><div class="us-stat-value">$${u.last_7_days_total.toFixed(2)}</div></div>
          <div class="us-stat"><div class="us-stat-label">This month</div><div class="us-stat-value">$${u.month_total.toFixed(2)}</div></div>
          <div class="us-stat"><div class="us-stat-label">Previous month</div><div class="us-stat-value">$${u.previous_month_total.toFixed(2)}</div></div>
        </div>
      </div>
    </div>
  `;
}

function escapeHtml(s) {
  const d = document.createElement('div'); d.innerText = s || ''; return d.innerHTML;
}

loadUsage();
"""
    return _app_page("Usage & credits", body, script, extra_head=_USAGE_STYLE)
