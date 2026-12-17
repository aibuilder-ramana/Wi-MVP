"""The app pages render from wi_web_service/legacy/pages/: every @@marker@@ filled,
one shared escapeHtml, and the right sidebar item highlighted."""
import re

import pytest

from wi_web_service.legacy import app_ui

SIGNED_IN = {
    "settings": app_ui.render_settings_page, "workspace": app_ui.render_workspace_page,
    "circle": app_ui.render_circle_page, "invite": app_ui.render_invite_page, "usage": app_ui.render_usage_page,
}
ALL = {**SIGNED_IN, "login": app_ui.render_login_page, "login_phone": lambda: app_ui.render_login_page(False),
       "google_consent": lambda: app_ui.render_google_consent_page("gmail,calendar"),
       "welcome": lambda: app_ui.render_welcome_page("919999900000", "", "https://beta.getwi.app/mcp")}


@pytest.mark.parametrize("name", sorted(ALL))
def test_every_page_renders_completely_with_one_escape_helper(name):
    html = ALL[name]()
    assert html.startswith("<!doctype html>") and html.rstrip().endswith("</html>")
    assert "@@" not in html
    assert len(re.findall(r"function escapeHtml\(", html)) == 1
    assert "escapeHtmlLogin" not in html


@pytest.mark.parametrize("name", sorted(SIGNED_IN))
def test_the_signed_in_pages_highlight_their_own_section(name):
    html = SIGNED_IN[name]()
    assert f'<a class="active" href="/{name}"' in html
    assert html.count('class="active"') == 2          # sidebar + phone drawer
    assert "function toggleDrawer" in html


def test_the_consent_link_is_url_encoded():
    html = app_ui.render_google_consent_page("a b&c")
    assert "/api/connectors/google/connect?sources=a%20b%26c" in html


def test_a_marker_without_a_value_is_an_error():
    with pytest.raises(KeyError):
        app_ui._fill("google_consent.html")


# --- the welcome page (/): pick ChatGPT or WhatsApp, no sign-up form -----------------------------

def _welcome(number="+91 99999 00000", chatgpt=""):
    return app_ui.render_welcome_page(number, chatgpt, "https://beta.getwi.app/mcp")


def test_welcome_offers_only_chatgpt_and_whatsapp():
    html = _welcome()
    assert "Welcome to Wi" in html and 'id="phoneInput"' not in html          # no phone form
    assert "faded" not in html and "Claude" not in html and "Gemini" not in html
    for name, logo in (("ChatGPT", "brands/chatgpt.svg"), ("WhatsApp", "brands/whatsapp.svg")):
        assert f'<span class="choice-name">{name}</span>' in html and f'src="/static/{logo}"' in html
    assert 'id="choiceChatgpt" onclick="choose(\'chatgpt\')">' in html
    assert 'id="choiceWhatsapp" onclick="choose(\'whatsapp\')">' in html
    assert '<a href="/login">Sign in</a>' in html


def test_whatsapp_opens_the_app_on_a_phone_and_shows_a_qr_on_a_computer():
    html = _welcome()
    assert 'var WHATSAPP_LINK = "https://wa.me/919999900000?text=Hi%20Wi";' in html
    assert "window.location.href = WHATSAPP_LINK" in html and "function onPhone()" in html
    assert 'id="waQr"' in html and "qr.addData(WHATSAPP_LINK)" in html
    assert '<script src="/static/vendor/qrcode-generator-1.4.4.js"></script>' in html
    assert 'id="phoneInput"' not in html                                  # nobody types a number


def test_the_qr_library_is_served_by_wi_and_makes_no_requests():
    from pathlib import Path
    js = (Path(app_ui.__file__).parent.parent / "static" / "vendor" / "qrcode-generator-1.4.4.js").read_text()
    assert "Kazuhiko Arase" in js and "MIT license" in js
    for risky in ("XMLHttpRequest", "fetch(", "eval(", "new Function"):
        assert risky not in js


def test_without_a_whatsapp_number_the_choice_is_faded():
    html = _welcome(number="")
    assert 'id="choiceWhatsapp" onclick="choose(\'whatsapp\')" disabled>' in html


def test_chatgpt_goes_to_the_listing_or_shows_the_connector_address():
    listed = _welcome(chatgpt="https://chatgpt.com/apps/wi")
    assert 'var CHATGPT_APP_URL = "https://chatgpt.com/apps/wi";' in listed and "Install Wi in ChatGPT" in listed
    unlisted = _welcome()
    assert 'var CHATGPT_APP_URL = "";' in unlisted and "Add Wi to ChatGPT" in unlisted
    assert '<code id="mcpUrl">https://beta.getwi.app/mcp</code>' in unlisted


def test_the_brand_logos_are_plain_svg():
    from pathlib import Path
    folder = Path(app_ui.__file__).parent.parent / "static" / "brands"
    for name in ("chatgpt", "whatsapp", "google"):
        svg = (folder / f"{name}.svg").read_text()
        assert svg.startswith("<svg fill=") and "<script" not in svg and "href" not in svg


def test_the_listing_url_cannot_break_out_of_the_script():
    html = _welcome(chatgpt='https://x/"</script><script>alert(1)</script>')
    assert "</script><script>alert(1)" not in html


def test_sign_in_is_only_continue_with_google():
    html = app_ui.render_login_page()
    assert '<a class="google-btn" href="/auth/google">' in html and "Continue with Google" in html
    assert 'id="phoneInput"' not in html and "Send code" not in html
    assert '<a href="/">Get started</a>' in html


def test_sign_in_offers_the_free_messages_while_guests_are_on():
    html = app_ui.render_login_page(True, 3)
    assert '<a href="/">Try it first</a>: 3 free messages, <span class="nowrap">no sign-up.</span>' in html
    assert "Get started" not in html
    assert "1 free message," in app_ui.render_login_page(True, 1)
    assert "Gmail and Calendar stay off until you connect them" in html   # identity scopes only


def test_until_google_sign_in_is_on_the_phone_code_page_stays():
    html = app_ui.render_login_page(False)
    assert 'id="phoneInput"' in html and "Continue with Google" not in html
