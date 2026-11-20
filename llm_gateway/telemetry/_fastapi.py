"""Per-app instrumentation for the FastAPI services."""
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.trace import TracerProvider

from ._context import current_trace_id

REQUEST_ID_HEADER = "X-Request-ID"

# Railway's health probes and the scrape-free endpoints add nothing but noise.
_EXCLUDED_URLS = "health,favicon.ico,static/.*"


def instrument_app(app: FastAPI, tracer_provider: TracerProvider | None = None) -> None:
    """A server span per request (named by route template, so
    /expert/{token} is one series, not one per token) and HTTP metrics.
    Every response carries the request's trace id as X-Request-ID: the id
    to quote when reporting a problem, and the one to search for in
    Grafana. Call right after creating the app, before it serves."""
    FastAPIInstrumentor.instrument_app(app, tracer_provider=tracer_provider, excluded_urls=_EXCLUDED_URLS)

    @app.middleware("http")
    async def _request_id(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        response = await call_next(request)
        trace_id = current_trace_id()
        if trace_id:
            response.headers[REQUEST_ID_HEADER] = trace_id
        return response
