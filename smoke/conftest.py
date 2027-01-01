"""Post-deploy smoke tests: run against the LIVE services after every deploy
(the `deploy` job in .github/workflows/tests.yml), or by hand:

    SMOKE_EXPECTED_COMMIT=<sha> python -m pytest smoke -q

Every request is anonymous and harmless: health checks, page loads, and
probes that MUST be refused (no token, bad signature). Nothing here signs
in, sends a message, or touches user data.

Not part of the normal test run (CI's pytest lists its directories).
"""
import os
import time

import httpx
import pytest

URLS = {
    "web": os.environ.get("SMOKE_WEB_URL", "https://askwi.ai"),
    # beta.getwi.app is its own Railway service (wi-web-ui) built from the same
    # code as askwi.ai; it must run the same commit.
    "web_beta": os.environ.get("SMOKE_WEB_BETA_URL", "https://beta.getwi.app"),
    "super_root": os.environ.get("SMOKE_SUPER_ROOT_URL", "https://wi-super-root-production.up.railway.app"),
    "ingestion": os.environ.get("SMOKE_INGESTION_URL", "https://wi-ingestion-production.up.railway.app"),
    "llm_gateway": os.environ.get("SMOKE_LLM_GATEWAY_URL", "https://llm-gateway-production-eb05e64f.up.railway.app"),
}
SERVICE_NAMES = {"web": "wi-web-service", "web_beta": "wi-web-service", "super_root": "wi-super-root", "ingestion": "wi-connectors", "llm_gateway": "llm-gateway"}

EXPECTED_COMMIT = os.environ.get("SMOKE_EXPECTED_COMMIT", "")
WAIT_SECONDS = int(os.environ.get("SMOKE_WAIT_SECONDS", "900"))


@pytest.fixture(scope="session")
def http():
    with httpx.Client(timeout=20.0, follow_redirects=False, headers={"User-Agent": "wi-smoke-test"}) as client:
        yield client


@pytest.fixture(scope="session", autouse=True)
def deployed(http):
    """Waits until every service's /health reports SMOKE_EXPECTED_COMMIT, so
    the tests below run against the new code, not the old deployment still
    serving while the new one builds. Fails if that never happens - a build
    or startup failure on Railway keeps the old one serving."""
    if not EXPECTED_COMMIT:
        return
    deadline = time.monotonic() + WAIT_SECONDS
    pending = set(URLS)
    seen: dict[str, str] = {}
    while pending and time.monotonic() < deadline:
        for name in sorted(pending):
            try:
                body = http.get(f"{URLS[name]}/health").json()
                seen[name] = body.get("commit", "?")
                if seen[name] == EXPECTED_COMMIT:
                    pending.discard(name)
            except (httpx.HTTPError, ValueError) as exc:
                seen[name] = f"error: {type(exc).__name__}"
        if pending:
            time.sleep(15)
    if pending:
        pytest.fail(f"not on {EXPECTED_COMMIT[:7]} after {WAIT_SECONDS}s: " + ", ".join(f"{n}={seen.get(n)}" for n in sorted(pending)))
