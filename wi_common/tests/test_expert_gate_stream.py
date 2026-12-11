"""The gate with real sockets (plan-expert-server S02): an event stream passes
through as it happens, not when it ends, and a browser that leaves is noticed
by wi-expert. httpx's ASGI transport (test_expert_gate.py) buffers a whole
answer, so this needs two uvicorn servers on localhost: a fake wi-expert and
the real web app, with a real client in front.
"""
import asyncio
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.responses import StreamingResponse

from wi_common.config import get_settings as common_settings
from wi_common.tests.test_web_live_db import live_db, requires_db, session_cookie  # noqa: F401 - fixtures
from wi_web_service import main
from wi_web_service.auth import session as web_session
from wi_web_service.config import get_settings
from wi_web_service.expert_gate import use_client

TOKEN = "stream-test-service-token"  # noqa: S105 - a test value


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class _Server:
    def __init__(self, app, lifespan: str = "off") -> None:
        self.port = _free_port()
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="critical",
                                                    lifespan=lifespan))
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self) -> "_Server":
        self.thread.start()
        deadline = time.monotonic() + 15
        while not self.server.started:
            assert time.monotonic() < deadline, "server did not start"
            time.sleep(0.05)
        return self

    def __exit__(self, *exc) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=15)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


def _fake_expert(first_sent: threading.Event, release: threading.Event, closed: threading.Event) -> FastAPI:
    app = FastAPI()

    @app.get("/api/chats/events")
    async def events() -> StreamingResponse:
        async def stream():
            try:
                yield b"event: ready\ndata: 1\n\n"
                first_sent.set()
                while not release.is_set():
                    await asyncio.sleep(0.05)
                yield b"event: message\ndata: 2\n\n"
                await asyncio.sleep(60)         # an open stream: it only ends when the reader goes
            finally:
                closed.set()                    # cancelled when the reader went, or ended

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    return app


@requires_db
def test_an_event_stream_is_not_buffered_and_a_browser_that_leaves_is_noticed(live_db, monkeypatch):  # noqa: F811
    first_sent, release, closed = threading.Event(), threading.Event(), threading.Event()
    with _Server(_fake_expert(first_sent, release, closed)) as expert:
        monkeypatch.setattr(get_settings().app, "expert_server_enabled", True)
        monkeypatch.setattr(get_settings().app, "expert_server_url", expert.url)
        monkeypatch.setattr(common_settings().security, "internal_service_token", TOKEN)
        previous = use_client(None)           # a fresh connection, made on the gate's own loop
        try:
            user = live_db.user(name="Asha", phone_number="+918000000077")
            with _Server(main.app, lifespan="on") as gate:
                cookie = f"{web_session.SESSION_COOKIE}={session_cookie(user.id)}"
                with httpx.Client(timeout=10) as browser, browser.stream(
                    "GET", f"{gate.url}/api/chats/events", headers={"Cookie": cookie},
                ) as response:
                    assert response.status_code == 200
                    assert response.headers["content-type"].startswith("text/event-stream")
                    chunks = response.iter_raw()
                    # The first event arrives while wi-expert is still holding the stream open.
                    assert first_sent.wait(10) and not release.is_set()
                    assert b"event: ready" in next(chunks)
                    release.set()
                    assert b"event: message" in next(chunks)
                    assert not closed.is_set()
                # The browser is gone: the gate drops its connection to wi-expert, and wi-expert sees it.
                assert closed.wait(10), "wi-expert was never told the browser left"
        finally:
            use_client(previous)
