"""Minimal server-rendered onboarding UI: phone number first, Google
connect second. Plain HTML forms, no JS/build step - this is the "get
started" flow, not a product frontend, so it stays this simple on purpose.

Flow: "/" asks for a phone number -> POST /onboarding/start finds-or-creates
a User keyed by that number and either shows "connect Google" (no
GoogleConnection yet) or "already connected" (there is one) -> Google
consent attaches to that same phone-identified user (see auth/oauth.py's
onboarding_user_id) -> the callback lands on the same "connected, open
WhatsApp" page as the already-connected case.
"""
from html import escape

_STYLE = """
<style>
  :root { color-scheme: light; }
  body {
    margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center;
    background: #f6f5f3; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    color: #1c1b1a; padding: 24px; box-sizing: border-box;
  }
  .card {
    background: #fff; border: 1px solid #e7e5e1; border-radius: 12px;
    padding: 40px 36px; max-width: 380px; width: 100%; text-align: center;
  }
  h1 { font-size: 22px; margin: 0 0 8px; }
  p { color: #66625c; font-size: 14px; line-height: 1.5; margin: 0 0 24px; }
  .btn {
    display: inline-block; width: 100%; box-sizing: border-box; padding: 12px 20px;
    border-radius: 8px; border: none; font-size: 15px; font-weight: 600; cursor: pointer;
    text-decoration: none;
  }
  .btn-primary { background: #1c1b1a; color: #fff; }
  .btn-primary:hover { background: #34322f; }
  .btn-secondary { background: transparent; color: #66625c; margin-top: 12px; }
  input[type=email], input[type=tel] {
    width: 100%; box-sizing: border-box; padding: 11px 14px; margin-bottom: 12px;
    border: 1px solid #d8d5d0; border-radius: 8px; font-size: 14px;
  }
  .badge {
    display: inline-block; background: #eef7ee; color: #2c6e2f; font-size: 13px;
    font-weight: 600; padding: 4px 12px; border-radius: 999px; margin-bottom: 16px;
  }
  .error { color: #a33; font-size: 13px; margin-top: -12px; margin-bottom: 16px; }
</style>
"""


def _page(body: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Wi</title>
{_STYLE}
</head>
<body><div class="card">{body}</div></body>
</html>"""


def render_phone_entry_page() -> str:
    return _page("""
<h1>Get started with Wi</h1>
<p>Enter your WhatsApp number so Wi knows it's you, then connect your
Google account to let Wi read your Gmail and Calendar.</p>
<form method="post" action="/onboarding/start">
  <input type="tel" name="phone_number" placeholder="+14155551234" required autofocus>
  <button class="btn btn-primary" type="submit">Continue</button>
</form>
""")


def render_connect_prompt_page(phone_number: str) -> str:
    safe_phone = escape(phone_number)
    return _page(f"""
<h1>Now connect Google</h1>
<p>Number saved: <strong>{safe_phone}</strong>. Last step - connect your
Google account so Wi can read your Gmail and Calendar.</p>
<a class="btn btn-primary" href="/auth/google/login">Connect Google Account</a>
""")


def render_already_connected_page(email: str, phone_number: str, whatsapp_number: str) -> str:
    safe_email = escape(email)
    safe_phone = escape(phone_number)
    wa_link = "https://wa.me/" + "".join(ch for ch in whatsapp_number if ch.isdigit())
    return _page(f"""
<div class="badge">Connected</div>
<h1>You're all set</h1>
<p><strong>{safe_email}</strong> is connected and linked to
<strong>{safe_phone}</strong>. Message Wi on WhatsApp and ask it anything
about your Gmail or Calendar.</p>
<a class="btn btn-primary" href="{wa_link}" target="_blank" rel="noopener">Open WhatsApp</a>
""")


def render_error_page(message: str) -> str:
    safe_message = escape(message)
    return _page(f"""
<h1>Something went wrong</h1>
<p class="error">{safe_message}</p>
<a class="btn btn-primary" href="/">Try again</a>
""")
