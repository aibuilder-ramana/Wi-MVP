"""The app pages render from wi_web_service/pages/: every @@marker@@ filled,
one shared escapeHtml, and the right sidebar item highlighted."""
import re

import pytest

from wi_web_service import app_ui

SIGNED_IN = {
    "settings": app_ui.render_settings_page, "workspace": app_ui.render_workspace_page,
    "circle": app_ui.render_circle_page, "invite": app_ui.render_invite_page, "usage": app_ui.render_usage_page,
}
ALL = {**SIGNED_IN, "login": app_ui.render_login_page,
       "google_consent": lambda: app_ui.render_google_consent_page("gmail,calendar")}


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


def test_the_admin_dashboard_page_loads_from_its_file():
    from wi_web_service.api import internal

    page = internal._PAGE
    assert page.startswith("<!doctype html>") and page.rstrip().endswith("</html>")
    assert "?token=" not in page                      # the dashboard uses the session, never a URL token
    assert "/internal/dashboard/summary" in page
