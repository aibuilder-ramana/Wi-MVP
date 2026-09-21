"""Records every real HTTP request a service handles into
endpoint_check_events - the same table the internal dashboard's own
on-demand safe-list checks write to (see wi_web_service/api/internal.py).
Lets the dashboard's Endpoints tab show genuine production usage of an
endpoint (a real sync trigger, a real WhatsApp webhook call) instead of
only its own synthetic health-check pings, without needing every route
individually instrumented by hand.
"""
import json
import time

from fastapi import FastAPI, Request
from starlette.concurrency import iterate_in_threadpool

from ..models import EndpointCheckEvent
from .database import db_manager

_EXCLUDED_PATHS = {"/health"}


def install_endpoint_logging(app: FastAPI, service_name: str) -> None:
    @app.middleware("http")
    async def _log_endpoint_call(request: Request, call_next):
        start = time.monotonic()
        response = await call_next(request)

        route = request.scope.get("route")
        path = route.path if route is not None else request.url.path
        if path in _EXCLUDED_PATHS:
            return response

        body_chunks = [chunk async for chunk in response.body_iterator]
        response.body_iterator = iterate_in_threadpool(iter(body_chunks))
        body = b"".join(body_chunks)

        latency_ms = int((time.monotonic() - start) * 1000)
        ok = response.status_code < 400
        detail = None
        if not ok:
            try:
                parsed = json.loads(body)
                detail = parsed.get("detail") if isinstance(parsed, dict) else None
            except Exception:
                detail = None
            if not detail:
                detail = f"HTTP {response.status_code}"

        try:
            async with db_manager.session() as session:
                session.add(EndpointCheckEvent(
                    service_name=service_name,
                    method=request.method,
                    path=path,
                    status="ok" if ok else "error",
                    http_status=response.status_code,
                    latency_ms=latency_ms,
                    detail=detail,
                ))
        except Exception:
            pass

        return response
