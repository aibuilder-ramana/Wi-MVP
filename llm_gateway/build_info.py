"""Which commit this process is running, for /health.

CI (and scripts/deploy.sh) write the commit into llm_gateway/BUILD_COMMIT just
before `railway up`. Every service's image copies llm_gateway, so the file
reaches all of them. Post-deploy smoke tests (smoke/) wait until every
service reports the commit that was just deployed. Not in git; "unknown"
for local runs.
"""
from functools import lru_cache
from pathlib import Path

_FILE = Path(__file__).resolve().parent / "BUILD_COMMIT"


@lru_cache(maxsize=1)
def build_commit() -> str:
    try:
        return _FILE.read_text(encoding="utf-8").strip() or "unknown"
    except OSError:
        return "unknown"
