"""The web service's own route modules (main.py only builds the app since the
2026-12-17 layout): tests replace a name in each module whose routes use it."""
from typing import Any

import pytest

from wi_web_service.auth import routes as code_signin
from wi_web_service.connectors import google_routes, swiggy_routes
from wi_web_service.legacy import routes as legacy_pages

ROUTE_MODULES = (legacy_pages, google_routes, swiggy_routes, code_signin)


def patch_routes(monkeypatch: pytest.MonkeyPatch, name: str, value: Any) -> None:
    found = False
    for module in ROUTE_MODULES:
        if hasattr(module, name):
            monkeypatch.setattr(module, name, value)
            found = True
    assert found, f"no route module uses {name}"
