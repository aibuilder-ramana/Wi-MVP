"""Query strings never reach a log line or telemetry: request lines from
uvicorn and httpx carry OAuth codes, state and verify tokens."""
import pytest

from llm_gateway.pii import mask_fields, mask_text


@pytest.mark.parametrize("text,expected", [
    ('HTTP Request: GET http://x.test/auth/callback/google?code=SECRET&state=s "HTTP/1.1 200 OK"',
     'HTTP Request: GET http://x.test/auth/callback/google?<redacted> "HTTP/1.1 200 OK"'),
    ('127.0.0.1:5000 - "GET /auth/callback?code=SECRET HTTP/1.1" 302',
     '127.0.0.1:5000 - "GET /auth/callback?<redacted> HTTP/1.1" 302'),
    ("GET /meta/webhook?hub.verify_token=TOKEN&hub.challenge=1", "GET /meta/webhook?<redacted>"),
    ("https://getwi.app/privacy has no query", "https://getwi.app/privacy has no query"),
    ("is it 3/4?yes or a question? sure", "is it 3/4?yes or a question? sure"),
])
def test_query_strings_are_cut_from_urls_and_request_paths(text, expected):
    assert mask_text(text) == expected


def test_the_uvicorn_access_line_is_masked_in_every_field():
    line = mask_fields({"message": '1.2.3.4 - "GET /auth/swiggy/callback?code=abc&state=def HTTP/1.1" 200'})
    assert "abc" not in line["message"] and "?<redacted>" in line["message"]
