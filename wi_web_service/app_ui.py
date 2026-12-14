"""The app pages: / (the welcome page: pick ChatGPT or WhatsApp), /login
(Continue with Google), /settings, /workspace, /circle, /invite, /usage and the
Google consent step.

Each page's HTML, CSS and JavaScript live as plain files in pages/ (no
template engine, no build step); this module only fills in the few
dynamic parts, marked @@name@@ in those files. The scripts stay inline
in the page on purpose: the strict-CSP middleware (csp.py) rewrites
inline onclick= handlers - including ones the scripts build into HTML -
only in HTML responses it serves, not in separate .js files.

/login is one button, Continue with Google (auth/google_signin.py); while
that is switched off it is the phone-code page (login_phone.*), whose
endpoints (/auth/otp/*) the Claude connector's consent page also uses. The signed-in
pages are client-side pages (vanilla JS, no framework) wired to the JSON
API in api/settings.py, api/workspace.py and the others.
"""
import json
import re
from functools import cache
from html import escape
from pathlib import Path
from urllib.parse import quote

_PAGES = Path(__file__).parent / "pages"
_MARKER = re.compile(r"@@([a-z_]+)@@")
_SECTIONS = ("settings", "workspace", "invite", "circle", "usage")


@cache
def _file(name: str) -> str:
    return (_PAGES / name).read_text(encoding="utf-8")


def _fill(name: str, **values: str) -> str:
    """The file with every @@marker@@ replaced; a marker without a value
    (or a value without a marker) is a bug, so both raise."""
    text = _file(name)
    found = set(_MARKER.findall(text))
    if found != set(values):
        raise KeyError(f"{name}: markers {sorted(found)} vs values {sorted(values)}")
    return _MARKER.sub(lambda m: values[m.group(1)], text)


def _active(active: str) -> dict[str, str]:
    return {f"{section}_class": ' class="active"' if section == active else "" for section in _SECTIONS}


def _app_page(title: str, body: str, script: str = "", extra_head: str = "") -> str:
    return _fill(
        "layout.html", title=escape(title), app_head=_file("app_head.html"),
        extra_head=extra_head, body=body, script=_file("common.js") + script,
    )


def _signed_in_page(page: str, title: str, extra_head: str = "") -> str:
    """A signed-in page: its body (with the sidebar and the phone-width
    drawer), the shared drawer script, then its own script."""
    body = _fill(
        f"{page}.html",
        sidebar=_fill("sidebar.html", **_active(page)),
        drawer=_fill("drawer.html", **_active(page)),
    )
    return _app_page(title, body, _file("drawer.js") + _file(f"{page}.js"), extra_head)


def render_google_consent_page(sources: str) -> str:
    """Wi's own in-context disclosure before Google's consent screen - see
    main.py's /connect/google docstring for why this exists as a separate
    step instead of linking straight to /api/connectors/google/connect.
    """
    continue_url = f"/api/connectors/google/connect?sources={quote(sources)}"
    body = _fill("google_consent.html", continue_url=continue_url)
    return _app_page("Connect Google", body, extra_head=_file("login_style.html"))


QR_SCRIPT = '<script src="/static/vendor/qrcode-generator-1.4.4.js"></script>'   # MIT, served from Wi itself


def render_welcome_page(whatsapp_number: str, chatgpt_app_url: str, mcp_url: str) -> str:
    """The first page anyone sees: Welcome to Wi, then where to use it.
    ChatGPT goes to Wi's ChatGPT app listing (chatgpt_app_url), or - until
    there is one - shows the connector address to add. WhatsApp opens the
    WhatsApp app on a phone, and on a computer shows a QR code (drawn in
    the page) that opens it on the phone; the first message there creates
    the account. Nobody types a phone number. Claude, Gemini and the Wi app
    are shown faded. Signing in (/login) is for people already using Wi."""
    number = "".join(c for c in whatsapp_number if c.isdigit())
    link = f"https://wa.me/{number}?text={quote('Hi Wi')}"
    body = _fill(
        "welcome.html",
        chatgpt_disabled="", chatgpt_note="Install Wi in ChatGPT" if chatgpt_app_url else "Add Wi to ChatGPT",
        mcp_url=escape(mcp_url),
        whatsapp_disabled="" if number else " disabled",
        whatsapp_note="Chat with Wi" if number else "Coming soon",
        whatsapp_link=escape(link),
    )
    script = _fill("welcome.js", chatgpt_app_url=_js_string(chatgpt_app_url), whatsapp_link_js=_js_string(link))
    head = QR_SCRIPT + _file("login_style.html") + _file("welcome_style.html")
    return _app_page("Welcome to Wi", body, script, extra_head=head)


def _js_string(value: str) -> str:
    """A JSON string literal that can't end the <script> it sits in."""
    return json.dumps(value).replace("</", "<\\/")


def render_login_page(google: bool = True, free_messages: int = 0) -> str:
    """Continue with Google (auth/google_signin.py). Until Google sign-in is
    switched on (GOOGLE_SIGNIN_MODE), the phone-code page it replaces, so
    the website never has no way in. free_messages: what a new visitor gets
    without signing in (0 when guests are off), offered under the card."""
    if not google:
        return _app_page("Sign in", _fill("login_phone.html"), _file("login_phone.js"), extra_head=_file("login_style.html"))
    if free_messages > 0:
        plural = "message" if free_messages == 1 else "messages"
        try_line = f'New to Wi? <a href="/">Try it first</a>: {free_messages} free {plural}, <span class="nowrap">no sign-up.</span>'
    else:
        try_line = 'New to Wi? <a href="/">Get started</a>'
    return _app_page("Sign in", _fill("login.html", try_line=try_line), _file("login.js"),
                     extra_head=_file("login_style.html") + _file("welcome_style.html") + _file("signin_style.html"))


def render_settings_page() -> str:
    return _signed_in_page("settings", "Settings")


def render_workspace_page() -> str:
    return _signed_in_page("workspace", "Workspace")


def render_circle_page() -> str:
    """Circle Intelligence - browses the real expertise_* network graph
    (wi_common.db.models.expertise) via /api/circle/*. Only meaningful
    for the one account that data has been populated for; any other
    signed-in user correctly sees empty circles here, not fabricated ones.
    """
    return _signed_in_page("circle", "Circle", extra_head=_file("circle_style.html"))


def render_invite_page() -> str:
    return _signed_in_page("invite", "Invite people")


def render_usage_page() -> str:
    return _signed_in_page("usage", "Usage & credits", extra_head=_file("usage_style.html"))
