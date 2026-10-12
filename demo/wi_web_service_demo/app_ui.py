"""The one demo-specific page render - moved out of wi_web_service/app_ui.py
2026-10-12, alongside every other demo-account-specific file. Imports
_app_page/_LOGIN_STYLE back from wi_web_service.app_ui on purpose (the
same shared presentation helpers every other page uses) rather than
duplicating them here.
"""
from wi_web_service.app_ui import _app_page, _LOGIN_STYLE


def render_google_choose_page() -> str:
    """Reached from /workspace's "Connect" button (see app_ui.py's
    connectorRow's demoAvailable branch) instead of going straight to
    /connect/google - the demo option needs its own step since picking it
    skips OAuth entirely (see api/workspace.py's connect_demo_google, in
    this same demo package).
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
