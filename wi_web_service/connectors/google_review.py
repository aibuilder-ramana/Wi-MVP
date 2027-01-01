"""Standalone host for the same Google dialog used inside both web apps.

A plain link must work in a new tab, from the legacy workspace and from
WhatsApp. Only the last button starts OAuth. No user data is templated.
"""
from html import escape
from typing import Literal

from fastapi.responses import HTMLResponse


def review_page(mode: Literal["user", "whatsapp", "expert", "calendar", "booking"]) -> HTMLResponse:
    # Keep the fragment credential out of the URL, page history and all GETs.
    # Never consume a link for a preview, or when the person cancels.
    whatsapp = """
<form method="post" action="/connect/whatsapp" id="link-form" hidden>
  <input name="token" type="hidden" autocomplete="off">
  <input name="sources" type="hidden">
</form>
<script>
  {
    const fragment = window.location.hash.slice(1);
    history.replaceState(null, "", window.location.pathname);
    try {
      document.getElementById("link-form").elements.token.value = decodeURIComponent(fragment);
    } catch { /* The dialog shows recovery instructions for a malformed link. */ }
  }
  // Opening another link in this same tab can change only the fragment.
  // Always start a fresh review instead of swapping accounts mid-dialog.
  window.addEventListener("hashchange", () => {
    if (window.location.hash) window.location.reload();
  });
</script>""" if mode == "whatsapp" else ""
    return HTMLResponse(f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex,nofollow">
<title>Connect Google to Wi</title>
<style>
  /* Wi's page behind the dialog: light only, Wi's background, ink and font (tokens.css). */
  :root {{ color-scheme: light }}
  body {{ margin:0; font:15px/1.5 Inter, system-ui, -apple-system, "Segoe UI", sans-serif; display:grid;
         min-height:100dvh; place-items:center; background:#f5f8fd; color:#0e2f6b }}
  main {{ padding:24px; text-align:center }}
  a {{ color:#1f5fd1; font-weight:600 }}
</style>
</head><body data-google-review="{mode}">
{whatsapp}
<main><p>Connect Google to Wi</p>
<noscript>Enable JavaScript to review your Google permissions.</noscript>
<a href="/">Return to Wi</a></main>
<script type="module" src="/static/google-connect/dialog.js"></script>
</body></html>""", headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


def whatsapp_handoff(authorization_url: str) -> HTMLResponse:
    """End the POST on our own origin. Chromium enforces form-action 'self'
    across redirects too. The subsequent navigation carries no link token.
    """
    return HTMLResponse(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Opening Google</title></head>
<body><p>Opening Google… <a id="google" href="{escape(authorization_url)}">Continue to Google</a></p>
<script>window.location.replace(document.getElementById("google").href);</script>
</body></html>""", headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
