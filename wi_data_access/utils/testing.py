"""Guard for tests that destroy data (TRUNCATE, drop_all). Every such test
fixture calls this on the database URL it was handed before touching it, so
a mistyped URL can never point a destructive test at a real database.
"""
from sqlalchemy.engine import make_url

_DISPOSABLE_NAME_HINTS = ("test", "scratch", "tmp", "disposable")
_REMOTE_HOST_HINTS = ("railway", "rlwy.net", "amazonaws.com", "supabase", "neon.tech", "azure", "googleusercontent")


def assert_disposable_database(url: str) -> None:
    """Raises unless `url` clearly names a throwaway database: the database
    name must contain test/scratch/tmp/disposable and the host must not look
    like a hosted (production) provider."""
    parsed = make_url(url)
    name = (parsed.database or "").lower()
    host = (parsed.host or "").lower()
    if not any(hint in name for hint in _DISPOSABLE_NAME_HINTS) or any(hint in host for hint in _REMOTE_HOST_HINTS):
        raise RuntimeError(
            f"Refusing to run destructive tests against database {parsed.database!r} on host {parsed.host!r}: "
            "the name must contain test/scratch/tmp/disposable and the host must not be a hosted provider."
        )
