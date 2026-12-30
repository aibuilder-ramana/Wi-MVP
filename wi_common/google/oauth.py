"""Google OAuth manager: the consent flow, token refresh, and API client
construction, shared by wi_web_service (grants the connection) and
wi_connectors (uses it to fetch data).
"""
import asyncio
import logging
import os
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from time import monotonic, time
from typing import Any, TypedDict, cast

# Google returns every scope a user has EVER granted this app, not just
# the ones this specific request asked for - so a user who granted
# gmail.metadata/calendar.readonly before those were dropped in favor of
# gmail.readonly/calendar.calendarlist.readonly still gets them back on
# every subsequent consent, until they revoke access on Google's own
# account-permissions page. oauthlib treats that mismatch as a hard error
# by default; this is the standard, documented fix (not a workaround) -
# must be set before Flow is ever constructed below.
os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2 import id_token as google_id_token
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build

from wi_common.config import get_settings
from wi_common.db.models import GoogleConnection
from wi_common.security.encryption import TokenEncryption
from wi_common.telemetry import get_meter

logger = logging.getLogger("wi_common.google.oauth")


class InvalidGoogleGrant(Exception):
    """Google explicitly rejected the refresh grant. The user must reconnect."""


def granted_scopes(creds: Credentials) -> list[str]:
    """The scopes Google actually granted. `creds.scopes` is only what was
    asked for: each scope has its own box on Google's consent screen, so a
    user can grant less, and saving the asked-for list made every later
    refresh fail (invalid_scope)."""
    granted = creds.granted_scopes
    if isinstance(granted, str):
        granted = granted.split()
    return sorted(set(granted or []))


class GoogleCredentials:
    """Wrapper for Google OAuth credentials."""

    def __init__(  # noqa: PLR0913 - mirrors google.oauth2 Credentials' fields, passed by name
        self,
        # None until the credentials have been refreshed at least once.
        access_token: str | None,
        refresh_token: str,
        token_uri: str,
        client_id: str,
        client_secret: str,
        scopes: list[str],
        expiry: datetime | None = None
    ):
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.token_uri = token_uri
        self.client_id = client_id
        self.client_secret = client_secret
        self.scopes = scopes
        self.expiry = expiry

    def to_credentials(self) -> Credentials:
        """Convert to google.oauth2.credentials.Credentials."""
        return Credentials(
            token=self.access_token,
            refresh_token=self.refresh_token,
            token_uri=self.token_uri,
            client_id=self.client_id,
            client_secret=self.client_secret,
            scopes=self.scopes,
            expiry=self.expiry
        )

    @classmethod
    def from_credentials(cls, creds: Credentials, client_id: str, client_secret: str) -> "GoogleCredentials":
        return cls(
            access_token=creds.token,
            refresh_token=creds.refresh_token,
            token_uri=creds.token_uri,
            client_id=client_id,
            client_secret=client_secret,
            scopes=creds.scopes,
            expiry=creds.expiry
        )


@dataclass
class GoogleProfile:
    """The identity claims needed to find-or-create a User/GoogleConnection."""
    subject_id: str
    email: str
    email_verified: bool
    name: str | None = None
    picture: str | None = None
    given_name: str | None = None
    family_name: str | None = None


class ExchangedGoogleTokens(TypedDict):
    """What exchange_code_for_tokens returns: the fresh grant plus who
    granted it."""

    access_token: str | None
    refresh_token: str | None
    token_uri: str | None
    # Flow always sets the scopes it was built with.
    scopes: list[str]
    expiry: str | None  # ISO 8601
    profile: GoogleProfile


class RefreshedGoogleToken(TypedDict):
    """What refresh_access_token returns on success."""

    access_token: str
    # google-auth keeps the refresh token it was given when Google's
    # refresh response doesn't include a new one, so this is always set.
    refresh_token: str
    expiry: str | None  # ISO 8601


class _GoogleClientConfig(TypedDict):
    """The "web" entry of a Google OAuth client-secrets file."""

    client_id: str
    client_secret: str
    auth_uri: str
    token_uri: str
    redirect_uris: list[str]


_meter = get_meter("wi.google")
_refreshes = _meter.create_counter("wi.google.refresh", unit="{attempt}")
_refresh_seconds = _meter.create_histogram("wi.google.refresh.duration", unit="s")
_grants = _meter.create_counter("wi.google.consent", unit="{grant}")


class _TurnTokens:
    """Only live for the caller's operation. Replaced credentials always miss."""

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.tokens: dict[tuple[uuid.UUID, str], tuple[float, RefreshedGoogleToken]] = {}


_turn: ContextVar[_TurnTokens | None] = ContextVar("google_turn", default=None)


@asynccontextmanager
async def token_scope() -> AsyncIterator[None]:
    cache = _TurnTokens()
    previous = _turn.set(cache)
    try:
        yield
    finally:
        cache.tokens.clear()
        _turn.reset(previous)


class GoogleOAuthManager:
    """Manages Google OAuth flows, token refresh, and API client construction."""

    # Scopes for identifying who's signing in - always requested alongside
    # whichever data scopes the caller asks for, since a connection is
    # useless without knowing whose account it is.
    IDENTITY_SCOPES = [
        "openid",
        "https://www.googleapis.com/auth/userinfo.email",
        "https://www.googleapis.com/auth/userinfo.profile",
    ]

    # Scopes for different Google services.
    #
    # gmail: narrowed back from gmail.modify to gmail.readonly + gmail.send
    # (2026-10-29) - confirmed live that no code anywhere uses gmail.modify's
    # extra capability (label changes, trash, mark read/unread); every real
    # call is either a read (.list()/.get()) or confirm_send_email's
    # .send(). gmail.modify is a Restricted scope (requires an annual CASA
    # security assessment to get approved); gmail.readonly and gmail.send
    # are both Sensitive, not Restricted - narrowing to what's actually
    # used removes the CASA requirement entirely, not just a least-
    # privilege nicety. An already-connected user's existing gmail.modify
    # grant keeps working untouched (connectors/gmail.py's REQUIRED_SCOPES
    # still recognizes it) - this only changes what NEW connections request.
    #
    # calendar: narrowed from the full calendar scope to calendar.events
    # (2026-11-16) - calendar_tool.py only ever lists/creates/edits/deletes
    # events on calendarId="primary"; it never manages the calendar list
    # or calendar-level sharing/ACLs, which the full scope's user-facing
    # description ("See, edit, share, and permanently delete all the
    # calendars you can access") implies but calendar.events's
    # ("View and edit events on all your calendars") does not. Both are
    # Sensitive, not Restricted, per Google's published restricted-scopes
    # list - narrowing doesn't trade up to a CASA requirement. An already-
    # connected user's existing full-calendar grant keeps working
    # untouched (calendar_connector.py's REQUIRED_SCOPES already
    # recognizes calendar.events alongside it) - this only changes what
    # NEW connections request.
    SCOPES = {
        'gmail': [
            'https://www.googleapis.com/auth/gmail.readonly',
            'https://www.googleapis.com/auth/gmail.send',
        ],
        'calendar': [
            'https://www.googleapis.com/auth/calendar.events',
        ],
        'contacts': [
            'https://www.googleapis.com/auth/contacts',
        ],
        'tasks': [
            'https://www.googleapis.com/auth/tasks',
        ],
        'documents': [
            'https://www.googleapis.com/auth/documents',
        ],
        'spreadsheets': [
            'https://www.googleapis.com/auth/spreadsheets',
        ],
        'presentations': [
            'https://www.googleapis.com/auth/presentations',
        ],
    }

    def __init__(self) -> None:
        self.settings = get_settings()
        self.encryption = TokenEncryption()

    def _client_config(self, redirect_uri: str) -> dict[str, _GoogleClientConfig]:
        return {
            "web": {
                "client_id": self.settings.google.client_id,
                "client_secret": self.settings.google.client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [redirect_uri],
            }
        }

    def get_authorization_url(
        self,
        scopes: list[str],
        redirect_uri: str,
        state: str,
    ) -> tuple[str, str]:
        """Build the Google consent screen URL for the given scopes.

        `state` is generated and verified by the caller (e.g. via a
        short-lived cookie) - this manager doesn't hold any server-side
        session state of its own.

        Returns (authorization_url, code_verifier). Google requires PKCE
        on this client, so `Flow` generates a code_verifier here and
        embeds its code_challenge in the URL - the caller must hold onto
        code_verifier (same way it holds `state`) and pass it back into
        exchange_code_for_tokens, since a *different* Flow instance
        handles the callback and has no way to recover it otherwise.
        """
        flow = Flow.from_client_config(
            self._client_config(redirect_uri),
            scopes=[*self.IDENTITY_SCOPES, *scopes],
        )
        flow.redirect_uri = redirect_uri

        authorization_url, _ = flow.authorization_url(
            access_type='offline',
            include_granted_scopes='true',
            state=state,
            # The picker lets users select the linked identity on a shared device.
            # Explicit consent requests a refresh token even on reconnect.
            prompt='select_account consent',
        )
        return authorization_url, flow.code_verifier

    def get_identity_authorization_url(self, redirect_uri: str, state: str) -> tuple[str, str]:
        """Consent URL for WHO the user is and nothing else (openid, email,
        profile): no data scopes, no offline access. Used by the Wi Experts
        onboarding, which only needs a verified name and email. Returns
        (authorization_url, code_verifier) like get_authorization_url."""
        flow = Flow.from_client_config(self._client_config(redirect_uri), scopes=list(self.IDENTITY_SCOPES))
        flow.redirect_uri = redirect_uri
        authorization_url, _ = flow.authorization_url(access_type="online", state=state, prompt="select_account")
        return authorization_url, flow.code_verifier

    def exchange_identity_code(self, code: str, redirect_uri: str, code_verifier: str) -> GoogleProfile:
        """The verified identity behind an identity-only grant. The tokens
        are dropped right here: nothing is stored or refreshed. Blocking
        (google-auth's Flow is sync): call it from a thread."""
        flow = Flow.from_client_config(
            self._client_config(redirect_uri), scopes=list(self.IDENTITY_SCOPES), code_verifier=code_verifier,
        )
        flow.redirect_uri = redirect_uri
        flow.fetch_token(code=code, timeout=15)
        return self._verify_identity(flow.credentials)

    async def exchange_code_for_tokens(
        self,
        code: str,
        redirect_uri: str,
        scopes: list[str],
        code_verifier: str | None = None,
    ) -> ExchangedGoogleTokens:
        """Exchange an authorization code for tokens plus the caller's identity.

        code_verifier must be the same value get_authorization_url()
        returned for this flow - PKCE requires it match the code_challenge
        sent in the original authorization request. The blocking exchange
        runs in a worker thread.
        """
        return await asyncio.to_thread(
            self._exchange_code_for_tokens_sync, code, redirect_uri, scopes, code_verifier,
        )

    def _exchange_code_for_tokens_sync(
        self,
        code: str,
        redirect_uri: str,
        scopes: list[str],
        code_verifier: str | None = None,
    ) -> ExchangedGoogleTokens:
        """The blocking exchange; call it from a worker thread (or via
        exchange_code_for_tokens)."""
        flow = Flow.from_client_config(
            self._client_config(redirect_uri),
            scopes=[*self.IDENTITY_SCOPES, *scopes],
            code_verifier=code_verifier,
        )
        flow.redirect_uri = redirect_uri
        flow.fetch_token(code=code, timeout=15)
        creds = flow.credentials

        profile = self._verify_identity(creds)
        granted = granted_scopes(creds)
        _grants.add(1, {"partial": not set(scopes).issubset(granted)})

        return {
            'access_token': creds.token,
            'refresh_token': creds.refresh_token,
            'token_uri': creds.token_uri,
            'scopes': granted,
            'expiry': creds.expiry.isoformat() if creds.expiry else None,
            'profile': profile,
        }

    def _verify_identity(self, creds: Credentials) -> GoogleProfile:
        """Verify the id_token returned alongside the access token and pull
        out who actually granted consent - never trust an unverified claim.
        """
        claims = google_id_token.verify_oauth2_token(
            creds.id_token, Request(), self.settings.google.client_id
        )
        return GoogleProfile(
            subject_id=claims["sub"],
            email=claims["email"],
            email_verified=bool(claims.get("email_verified", False)),
            name=claims.get("name"),
            picture=claims.get("picture"),
            given_name=claims.get("given_name"),
            family_name=claims.get("family_name"),
        )

    async def refresh_access_token(
        self,
        connection_id: uuid.UUID,
        encrypted_refresh_token: str,
        scopes: list[str],
        *,
        raise_on_invalid_grant: bool = False,
    ) -> RefreshedGoogleToken | None:
        """Refresh the access token. `scopes` is the connection's saved
        grant, kept for callers; it is never sent to Google - see
        refresh_access_token_sync. Only callers responsible for changing
        connection state opt into InvalidGoogleGrant. Legacy callers still
        receive None on any failure.

        The OAuth client is synchronous, so the blocking refresh runs in a
        worker thread and never holds the event loop.
        """
        async def fetch() -> RefreshedGoogleToken | None:
            start = monotonic()
            try:
                return await asyncio.to_thread(
                    self.refresh_access_token_sync, connection_id, encrypted_refresh_token, scopes,
                    raise_on_invalid_grant=raise_on_invalid_grant,
                )
            finally:
                _refresh_seconds.record(monotonic() - start)

        cache = _turn.get()
        if cache is None:
            return await fetch()
        key = (connection_id, encrypted_refresh_token)
        async with cache.lock:
            cached = cache.tokens.get(key)
            if cached is not None and cached[0] > monotonic():
                return cached[1]
            token = await fetch()
            if token and token["expiry"]:
                expiry = datetime.fromisoformat(token["expiry"])
                if expiry.tzinfo is None:
                    expiry = expiry.replace(tzinfo=UTC)
                remaining = expiry.timestamp() - time()
                if remaining > 60:
                    cache.tokens[key] = (monotonic() + min(60, remaining - 60), token)
            return token

    def refresh_access_token_sync(
        self,
        connection_id: uuid.UUID,
        encrypted_refresh_token: str,
        scopes: list[str],
        *,
        raise_on_invalid_grant: bool = False,
    ) -> RefreshedGoogleToken | None:
        """The blocking refresh; call it from a worker thread (or via
        refresh_access_token) so a slow Google never freezes the loop.

        No scope list goes with the refresh: Google then returns a token for
        exactly what the user granted. Asking for a scope they never granted
        (one box left unticked on the consent screen) is refused outright
        with invalid_scope - live 2026-12-29 that broke a brand-new
        connection within a second of "You're connected!"."""
        del scopes
        try:
            refresh_token = self.encryption.decrypt(encrypted_refresh_token)['refresh_token']

            creds = Credentials(
                token=None,
                refresh_token=refresh_token,
                token_uri="https://oauth2.googleapis.com/token",  # noqa: S106 - a public endpoint URL, not a secret
                client_id=self.settings.google.client_id,
                client_secret=self.settings.google.client_secret,
            )

            creds.refresh(partial(Request(), timeout=12))
            _refreshes.add(1, {"outcome": "success"})

            return {
                # A refresh() that returned without raising always sets token.
                'access_token': cast(str, creds.token),
                'refresh_token': creds.refresh_token,
                'expiry': creds.expiry.isoformat() if creds.expiry else None
            }
        except RefreshError as exc:
            # google-auth puts the token endpoint's parsed response in args[1].
            # Never infer revocation from free text or log the response body.
            response = exc.args[1] if len(exc.args) > 1 else None
            if isinstance(response, dict) and response.get("error") == "invalid_grant" and not exc.retryable:
                _refreshes.add(1, {"outcome": "invalid_grant"})
                logger.warning("Google rejected refresh grant for %s", connection_id)
                if raise_on_invalid_grant:
                    raise InvalidGoogleGrant from None
            else:
                code = response.get("error") if isinstance(response, dict) else None
                category = code if code in ("invalid_scope", "invalid_client", "temporarily_unavailable") else "other"
                _refreshes.add(1, {"outcome": category})
                logger.warning("Google refresh failed for %s (%s, retryable=%s)", connection_id, category, exc.retryable)
        except Exception as exc:  # noqa: BLE001 - unexpected failures never invalidate a grant
            _refreshes.add(1, {"outcome": "transport_or_internal"})
            logger.error("Google refresh failed for %s (%s)", connection_id, type(exc).__name__)
        return None

    def get_credentials(self, connection: 'GoogleConnection', access_token: str) -> Credentials:
        """Build a Credentials object for an already-refreshed access token.

        GoogleConnection only ever stores encrypted_refresh_token at rest - callers
        must resolve a live access token via refresh_access_token() first.
        """
        return Credentials(
            token=access_token,
            refresh_token=self.encryption.decrypt(connection.encrypted_refresh_token)['refresh_token'],
            token_uri="https://oauth2.googleapis.com/token",  # noqa: S106 - a public endpoint URL, not a secret
            client_id=self.settings.google.client_id,
            client_secret=self.settings.google.client_secret,
            # An SDK-managed refresh must also omit the requested scope list.
        )

    def build_service(self, connection: 'GoogleConnection', access_token: str, service_name: str, version: str) -> Any:
        """Build Google API service (a googleapiclient Resource - untyped, so Any)."""
        creds = self.get_credentials(connection, access_token)
        return build(service_name, version, credentials=creds)

    def get_required_scopes(self, services: list[str]) -> list[str]:
        """Get combined scopes for multiple services."""
        scopes = set()
        for service in services:
            if service in self.SCOPES:
                scopes.update(self.SCOPES[service])
        return list(scopes)


GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"


async def revoke_google_access(encrypted_refresh_token: str) -> bool:
    """Revokes the user's grant at Google (the refresh token and every
    access token minted from it), so a disconnected or deleted account
    leaves Wi with no way back into the mailbox. True if Google confirmed
    the revocation or the token was already invalid."""
    import httpx

    if not encrypted_refresh_token:
        return True
    try:
        refresh_token = TokenEncryption().decrypt(encrypted_refresh_token)["refresh_token"]
    except Exception:
        logger.exception("could not decrypt refresh token for revocation")
        return False
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                GOOGLE_REVOKE_URL, data={"token": refresh_token},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
    except httpx.HTTPError:
        logger.exception("google token revocation request failed")
        return False
    # 400 invalid_token: already revoked or expired - nothing left to revoke.
    return response.status_code == 200 or (
        response.status_code == 400 and "invalid_token" in response.text
    )
