"""HTTP parameter pollution (CASA 5.1.1): every Wi service refuses a request
that repeats a query parameter, before any route runs."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from llm_gateway.security import DUPLICATE_QUERY_DETAIL, duplicate_query_keys, install_security_headers
from wi_common.security import service_auth


@pytest.mark.parametrize(("query", "repeated"), [
    ("", []),
    ("a=1&b=2", []),
    ("a=1&a=2", ["a"]),
    ("a=1&a=1", ["a"]),                    # the same value twice is still refused
    ("a=1&%61=2", ["a"]),                  # percent-encoded name
    ("a=&a=x", ["a"]),                     # blank values count
    ("user_id=x&b=1&user_id=y&b=2", ["user_id", "b"]),
])
def test_repeated_names_are_found_after_decoding(query, repeated):
    assert duplicate_query_keys(query) == repeated


def _wi_app():
    app = FastAPI()
    service_auth.install_http_hardening(app, csp="default-src 'none'", browser_facing=True)

    @app.get("/things")
    async def things(sources: str = "gmail"):
        return {"sources": sources}

    return TestClient(app)


def _gateway_app():
    app = FastAPI()
    install_security_headers(app)

    @app.get("/things")
    async def things(sources: str = "gmail"):
        return {"sources": sources}

    return TestClient(app)


@pytest.mark.parametrize("make", [_wi_app, _gateway_app], ids=["wi-services", "llm-gateway"])
def test_a_repeated_parameter_is_refused_before_the_route_runs(make):
    client = make()
    assert client.get("/things?sources=calendar").json() == {"sources": "calendar"}
    response = client.get("/things?sources=gmail&sources=calendar")
    assert response.status_code == 400 and response.json() == {"detail": DUPLICATE_QUERY_DETAIL}
    assert "Strict-Transport-Security" in response.headers        # still carries the security headers


@pytest.mark.parametrize("module", ["wi_web_service.main", "wi_super_root.agent.server", "wi_connectors.main", "llm_gateway.main"])
def test_every_service_app_has_the_guard(module):
    import importlib

    try:
        app = importlib.import_module(module).app
    except ImportError as error:                                   # a service whose deps aren't installed here
        pytest.skip(str(error))
    response = TestClient(app).get("/health?x=1&x=2")
    assert response.status_code == 400 and response.json() == {"detail": DUPLICATE_QUERY_DETAIL}
