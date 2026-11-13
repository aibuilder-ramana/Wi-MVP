"""wi-web-service's strict script CSP (wi_web_service/csp.py): per-response
nonce, no 'unsafe-inline' for scripts, inline handlers moved to data-on*,
and headers (including repeated Set-Cookie) preserved."""
import re

import pytest

pytest.importorskip("wi_web_service")

from fastapi import FastAPI  # noqa: E402
from fastapi.responses import HTMLResponse, JSONResponse  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from wi_web_service.csp import StrictCSPMiddleware, harden_html  # noqa: E402

PAGE = """<!doctype html><html><head><title>t</title></head><body>
<button onclick="sendCode()">Send</button>
<input oninput="filterCountries()" onfocus="onSearchFocus()" onblur="hideSuggestionsSoon()">
<script>el.innerHTML = `<a onclick="openPerson('${id}')">x</a>`;</script>
<p>user text: &lt;script&gt;alert(1)&lt;/script&gt;</p>
</body></html>"""


def test_handlers_become_data_attributes_and_scripts_get_the_nonce():
    out = harden_html(PAGE, "N0nce")
    assert not re.search(r'\son(click|change|input|keydown|focus|blur)="', out)
    for attr in ('data-onclick="sendCode()"', 'data-oninput="filterCountries()"',
                 'data-onfocus="onSearchFocus()"', 'data-onblur="hideSuggestionsSoon()"',
                 """data-onclick="openPerson('${id}')\""""):
        assert attr in out
    tags = re.findall(r"<script[^>]*>", out)
    assert len(tags) == 2 and all('nonce="N0nce"' in t for t in tags)
    assert "&lt;script&gt;alert(1)" in out


@pytest.fixture
def client():
    app = FastAPI()
    app.add_middleware(StrictCSPMiddleware)

    @app.get("/page")
    def page():
        r = HTMLResponse(PAGE)
        r.set_cookie("a", "1")
        r.set_cookie("b", "2")
        return r

    @app.get("/api")
    def api():
        return JSONResponse({"ok": True})

    return TestClient(app)


def test_each_page_gets_a_fresh_nonce_matching_its_scripts(client):
    first, second = client.get("/page"), client.get("/page")
    nonces = []
    for response in (first, second):
        csp = response.headers["content-security-policy"]
        script_src = re.search(r"script-src ([^;]+);", csp).group(1)
        assert "unsafe-inline" not in script_src and "unsafe-eval" not in script_src
        nonce = re.search(r"'nonce-([^']+)'", script_src).group(1)
        assert f'nonce="{nonce}"' in response.text
        nonces.append(nonce)
    assert nonces[0] != nonces[1]


def test_repeated_set_cookie_headers_survive(client):
    cookies = client.get("/page").headers.get_list("set-cookie")
    assert len(cookies) == 2 and cookies[0].startswith("a=1") and cookies[1].startswith("b=2")


def test_non_html_responses_get_a_script_policy_without_inline(client):
    csp = client.get("/api").headers["content-security-policy"]
    assert "script-src 'self';" in csp and "unsafe-inline" not in csp.split("style-src")[0]
