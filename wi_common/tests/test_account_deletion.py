"""Google revocation and the account-deletion order (stop watch -> revoke ->
forget token -> delete everything else), with every network call faked."""
import uuid
from types import SimpleNamespace

import httpx
import pytest

from wi_common.google import oauth


class _FakeHttp:
    def __init__(self, calls, responses=None, fail=None):
        self.calls, self.responses, self.fail = calls, responses or {}, fail

    def __call__(self, *args, **kwargs):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def _answer(self, method, url):
        self.calls.append((method, url))
        if self.fail and self.fail in url:
            raise httpx.ConnectError("down")
        status, text = self.responses.get(url, (200, "{}"))
        response = httpx.Response(status, text=text, request=httpx.Request(method, url))
        return response

    async def post(self, url, **kwargs):
        return self._answer("POST", url)

    async def delete(self, url, **kwargs):
        return self._answer("DELETE", url)


@pytest.mark.asyncio
async def test_revocation_posts_the_refresh_token_to_google(monkeypatch):
    calls = []
    monkeypatch.setattr(httpx, "AsyncClient", _FakeHttp(calls))
    monkeypatch.setattr(oauth, "TokenEncryption", lambda: SimpleNamespace(decrypt=lambda t: {"refresh_token": "r"}))
    assert await oauth.revoke_google_access("enc") is True
    assert calls == [("POST", oauth.GOOGLE_REVOKE_URL)]


@pytest.mark.asyncio
async def test_an_already_revoked_token_counts_as_revoked(monkeypatch):
    calls = []
    fake = _FakeHttp(calls, {oauth.GOOGLE_REVOKE_URL: (400, '{"error": "invalid_token"}')})
    monkeypatch.setattr(httpx, "AsyncClient", fake)
    monkeypatch.setattr(oauth, "TokenEncryption", lambda: SimpleNamespace(decrypt=lambda t: {"refresh_token": "r"}))
    assert await oauth.revoke_google_access("enc") is True


@pytest.fixture
def deletion(monkeypatch):
    pytest.importorskip("wi_web_service")
    from wi_web_service.api import account_deletion as module

    calls = []
    connection = SimpleNamespace(encrypted_refresh_token="enc", status="ACTIVE")

    class _Session:
        async def get(self, model, key):
            return connection

        async def execute(self, stmt):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [uuid.uuid4()]))

    class _CM:
        async def __aenter__(self):
            return _Session()

        async def __aexit__(self, *exc):
            return False

    async def revoke(token):
        calls.append(("REVOKE", token))
        return True

    monkeypatch.setattr(module.db_manager, "session", lambda: _CM())
    monkeypatch.setattr(module, "revoke_google_access", revoke)
    return module, calls, connection


@pytest.mark.asyncio
async def test_account_deletion_stops_the_watch_revokes_then_deletes_everything(deletion, monkeypatch):
    module, calls, connection = deletion
    monkeypatch.setattr(httpx, "AsyncClient", _FakeHttp(calls))
    await module.delete_account(uuid.uuid4())
    kinds = [c[0] if c[0] == "REVOKE" else c[1].split("/")[3] + ":" + c[0] for c in calls]
    assert kinds[:3] == ["sync:POST", "push:POST", "REVOKE"]
    assert calls[-1][0] == "DELETE" and "/internal/users/" in calls[-1][1]
    assert connection.encrypted_refresh_token == "" and connection.status == module.GoogleConnectionStatus.DISCONNECTED


@pytest.mark.asyncio
async def test_account_deletion_fails_loudly_when_the_rest_cannot_be_deleted(deletion, monkeypatch):
    module, calls, _ = deletion
    monkeypatch.setattr(httpx, "AsyncClient", _FakeHttp(calls, fail="/internal/users/"))
    with pytest.raises(module.AccountDeletionFailed):
        await module.delete_account(uuid.uuid4())
