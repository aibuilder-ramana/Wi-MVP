"""Interactive API docs (/docs, /redoc) and the schema (/openapi.json) are
for local development only. In production they hand an attacker a complete
map of every route and parameter - security scanners (OWASP ZAP, CASA)
flag them as information disclosure.

Off unless APP_ENV is explicitly "development": a service that doesn't set
APP_ENV at all (llm-gateway in Railway) must not fall back to exposing them.
"""
import os
from typing import Any


def api_docs_kwargs() -> dict[str, Any]:
    """Extra FastAPI(...) arguments: none in development, docs off otherwise."""
    if os.environ.get("APP_ENV", "").strip().lower() == "development":
        return {}
    return {"docs_url": None, "redoc_url": None, "openapi_url": None}
