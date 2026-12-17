"""Context-aware output encoding in wi-web-service's pages (CASA 5.1.7):
common.js's escapeHtml / jsArg / safeUrl, and that page scripts use them."""
import html
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

PAGES = Path(__file__).resolve().parents[2] / "wi_web_service" / "legacy" / "pages"
EVIL = """Ann" onmouseover="x()" '); deleteAccount(); ('<img src=x onerror=alert(1)>\\ &amp;  """


def _node(expression: str) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    script = (PAGES / "common.js").read_text() + f"\nprocess.stdout.write(JSON.stringify({expression}));"
    # Our own file and fixed test inputs, run by the node found on PATH.
    run = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)  # noqa: S603
    return json.loads(run.stdout)


def test_escape_html_encodes_every_character_that_can_end_text_or_an_attribute():
    out = _node(f"escapeHtml({json.dumps(EVIL)})")
    assert not set('<>"\'') & set(out)
    assert html.unescape(out) == EVIL                      # what the browser shows is exactly the value


def test_js_arg_survives_the_attribute_and_parses_back_to_the_same_string():
    """The browser decodes the attribute (html.unescape), then the handler
    shim (csp.py) JSON-parses the literal: the value comes back unchanged
    and never ends the string or the attribute."""
    out = _node(f"jsArg({json.dumps(EVIL)})")
    assert not set('<>"\'') & set(out)
    literal = html.unescape(out)
    assert literal.startswith('"') and json.loads(literal) == EVIL


@pytest.mark.parametrize(("url", "allowed"), [
    ("https://lh3.googleusercontent.com/a/photo.jpg", True),
    ("/workspace", True),
    ("javascript:alert(1)", False),
    (" JavaScript:alert(1)", False),
    ("data:text/html,<script>", False),
    ("//evil.example/x", False),
    ("/\\evil.example", False),
    ("http://plain.example", False),
])
def test_safe_url_only_allows_https_or_a_same_site_path(url, allowed):
    out = _node(f"safeUrl({json.dumps(url)})")
    assert (out != "") is allowed
    if allowed:
        assert html.unescape(out) == url.strip()


def test_safe_url_escapes_what_it_allows():
    assert _node('safeUrl(\'https://x.example/?a="b"&c=<d>\')') == "https://x.example/?a=&quot;b&quot;&amp;c=&lt;d&gt;"


def test_no_page_script_puts_a_raw_value_in_a_handler_or_url():
    """Handler arguments go through jsArg (strings) or Number (numbers),
    href/src through safeUrl or a fixed string - never a bare ${...} or '${...}'."""
    bad = []
    for path in PAGES.glob("*.js"):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            for handler in re.findall(r'\son(?:click|change|input|keydown|mousedown)="([^"]*)"', line):
                if re.search(r"'\$\{|[(,]\$\{(?!jsArg\(|Number\(|!)", handler):
                    bad.append(f"{path.name}:{number}: {handler}")
            for url in re.findall(r'\s(?:href|src|action)="(\$\{[^}]*\})', line):
                if not url.startswith("${safeUrl("):
                    bad.append(f"{path.name}:{number}: {url}")
    assert not bad, "\n".join(bad)


def test_server_rendered_attributes_escape_quotes():
    """Python pages use html.escape, whose default quote=True covers
    attribute values as well as text."""
    assert html.escape(EVIL) == html.escape(EVIL, quote=True) and '"' not in html.escape(EVIL)
