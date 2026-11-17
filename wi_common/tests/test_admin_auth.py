"""Internal dashboard auth: a signed-in admin session, or X-Admin-Token in a
header compared in constant time - never a token in the URL."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from wi_web_service.api import internal


def _request(headers=None):
    return SimpleNamespace(headers=headers or {}, cookies={})


@pytest.fixture
def admin(monkeypatch):
    settings = SimpleNamespace(admin=SimpleNamespace(phone_number="", token="s3cret-admin-token"))
    monkeypatch.setattr(internal, "get_settings", lambda: settings)

    async def nobody(request):
        return None

    monkeypatch.setattr(internal, "get_signed_in_user_or_none", nobody)
    return settings


async def test_the_header_token_lets_automated_calls_in(admin):
    await internal._require_admin(_request({"X-Admin-Token": "s3cret-admin-token"}))


@pytest.mark.parametrize("headers", [{}, {"X-Admin-Token": "wrong"}, {"X-Admin-Token": ""}])
async def test_a_missing_or_wrong_token_is_refused(admin, headers):
    with pytest.raises(HTTPException) as err:
        await internal._require_admin(_request(headers))
    assert err.value.status_code == 403


async def test_no_configured_token_means_refused_not_open(admin):
    admin.admin.token = ""
    with pytest.raises(HTTPException):
        await internal._require_admin(_request({"X-Admin-Token": ""}))


async def test_the_signed_in_admin_needs_no_token(admin, monkeypatch):
    admin.admin.phone_number = "+918307952536"

    async def signed_in(request):
        return SimpleNamespace(phone_number="+918307952536")

    monkeypatch.setattr(internal, "get_signed_in_user_or_none", signed_in)
    await internal._require_admin(_request())


def test_no_route_takes_the_token_from_the_url():
    for route in internal.router.routes:
        names = {p.name for p in getattr(route, "dependant", SimpleNamespace(query_params=[])).query_params}
        assert "token" not in names, route.path
    assert "?token=" not in internal.render_dashboard_page() if hasattr(internal, "render_dashboard_page") else True
