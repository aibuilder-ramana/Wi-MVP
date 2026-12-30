"""The shared "something went wrong" page for a failed Google OAuth
round-trip (bad/expired state, Google returning an error, a failed token
exchange) - used by /auth/callback in main.py. Plain HTML, no JS/build
step.

The anonymous phone-number-first onboarding flow that used to live in this
file (/onboarding/start, a phone-entry form, "now connect Google",
"you're all set") is gone - /login's phone+OTP flow is the only sign-in
path now, and Google is only ever connected by an already-signed-in user
via /api/connectors/google/connect.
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


def render_continue_page(action: str, title: str, message: str, expired: str) -> str:
    """The page a one-time WhatsApp link opens. The token is in the link's
    #fragment, which the browser never sends to us (CASA 2.1.1): this
    script copies it into the form, removes it from the address bar, and
    the Continue button POSTs it. Opening the page uses nothing, so a link
    preview or prefetch can't spend the link (CASA 1.3.2)."""
    return _page(f"""
<h1>{escape(title)}</h1>
<p>{escape(message)}</p>
<form method="post" action="{escape(action)}" id="link-form">
<input type="hidden" name="token" id="link-token" value="">
<button class="btn btn-primary" type="submit">Continue</button>
</form>
<p class="error" id="link-missing" hidden>{escape(expired)}</p>
<script>
(function () {{
  var token = '';
  try {{ token = decodeURIComponent(window.location.hash.slice(1)); }} catch (e) {{ token = ''; }}
  history.replaceState(null, '', window.location.pathname);
  if (!token) {{
    document.getElementById('link-form').hidden = true;
    document.getElementById('link-missing').hidden = false;
    return;
  }}
  document.getElementById('link-token').value = token;
}})();
</script>
""")


def google_connection_error(message: str, cancelled: bool = False) -> str:
    title = "Google connection cancelled" if cancelled else "Google connection incomplete"
    retry = "" if cancelled else '<a class="btn btn-primary" href="/connect/google">Try again</a>'
    return _page(f'<h1>{title}</h1><p>{escape(message)}</p>{retry} <a class="btn" href="/">Return to Wi</a>')


def render_error_page(message: str) -> str:
    safe_message = escape(message)
    return _page(f"""
<h1>Something went wrong</h1>
<p class="error">{safe_message}</p>
<a class="btn btn-primary" href="/">Try again</a>
""")
