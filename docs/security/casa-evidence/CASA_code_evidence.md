# CASA code evidence (Wi)

Code excerpts referenced by `docs/security/CASA_SUBMISSION.md`, extracted from `main` (`024c6b2`), the
code running in production. Excerpts only; called functions and libraries are not included.

## Session token

Created per sign-in (2.3.3), HS256 with the algorithm pinned, `exp` and `iat` checked (2.3.4), revocable server-side (2.2.3).

`wi_web_service/auth/session.py` line 26: `issue_session_cookie`

```python
def issue_session_cookie(response: Response, user_id: uuid.UUID) -> None:
    settings = get_settings().session
    now = datetime.now(UTC)
    max_age = timedelta(days=settings.max_age_days)
    token = jwt.encode(
        {"sub": str(user_id), "iat": now, "exp": now + max_age},
        settings.secret_key,
        algorithm=JWT_ALGORITHM,
    )
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(max_age.total_seconds()),
        httponly=True,
        secure=True,
        samesite="lax",
        domain=settings.cookie_domain or None,
    )
```

`wi_web_service/auth/session.py` line 60: `_decode`

```python
def _decode(token: str) -> tuple[uuid.UUID, int]:
    """(user_id, issued-at epoch seconds) from a valid session token."""
    settings = get_settings().session
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[JWT_ALGORITHM])
    except PyJWTError as error:
        raise HTTPException(status_code=401, detail="Invalid or expired session") from error
    subject = payload.get("sub")
    issued_at = payload.get("iat")
    if not subject or not isinstance(issued_at, int):
        raise HTTPException(status_code=401, detail="Invalid session")
    return uuid.UUID(subject), issued_at
```

`wi_web_service/auth/session.py` line 78: `_revoked`

```python
def _revoked(user: User, issued_at: int) -> bool:
    """True for a token issued at or before the user's last sign-out."""
    revoked_at = user.sessions_revoked_at
    return revoked_at is not None and issued_at <= int(revoked_at.timestamp())
```

`wi_web_service/auth/session.py` line 132: `get_current_user`

```python
async def get_current_user(request: Request) -> User:
    """FastAPI dependency - every /api/* route in settings.py/workspace.py
    takes this. Verifies the JWT's signature and expiry (jwt.decode
    checks `exp` itself, so an expired-but-otherwise-valid token still
    raises PyJWTError above), then loads the real User row - a session for a
    since-deleted user fails here too, not just a forged/expired token.
    """
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="Not signed in")
    user_id, issued_at = _decode(token)

    async with db_manager.session() as session:
        result = await session.execute(select(User).where(User.id == user_id))
        user: User | None = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=401, detail="Session refers to a deleted account")
    if _revoked(user, issued_at):
        raise HTTPException(status_code=401, detail="Signed out")
    return user
```

## Logout and session revocation

Logout stamps `sessions_revoked_at` and clears the cookie; every request refuses tokens issued at or before it (2.2.1).

`wi_web_service/main.py` line 487: `logout`

```python
@app.post("/auth/logout", response_model=None)
async def logout(request: Request, response: Response) -> dict[str, str]:
    await revoke_sessions(request)
    clear_session_cookie(response)
    return {"status": "signed_out"}
```

`wi_web_service/auth/session.py` line 46: `clear_session_cookie`

```python
def clear_session_cookie(response: Response) -> None:
    # Must match issue_session_cookie's domain= exactly - delete_cookie
    # with a different (or missing) Domain attribute doesn't clear the
    # real cookie, it just sets an unrelated second one, leaving the
    # original behind.
    settings = get_settings().session
    # Same flags as when it was set: the clearing Set-Cookie header must be
    # Secure and HttpOnly too, or a scanner reports a cookie without them
    # (CASA 2.3.1 / 2.3.2).
    response.delete_cookie(
        SESSION_COOKIE, domain=settings.cookie_domain or None, secure=True, httponly=True, samesite="lax",
    )
```

`wi_web_service/auth/session.py` line 84: `revoke_sessions`

```python
async def revoke_sessions(request: Request) -> None:
    """Sign-out: end every session of the user this cookie belongs to. A
    missing, invalid or already-revoked cookie is a no-op."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return
    try:
        user_id, _issued_at = _decode(token)
    except HTTPException:
        return
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
        if user is not None:
            user.sessions_revoked_at = datetime.now(UTC)
```

## Re-authentication before account deletion

Deleting the account needs a fresh one-time code sent to the account's WhatsApp number (2.4.1).

`wi_web_service/api/settings.py` line 102: `send_delete_code`

```python
@router.post("/delete-code", response_model=None)
async def send_delete_code(user: User = CurrentUser) -> dict[str, str]:
    """Sends a one-time code to the account's own WhatsApp number, to
    confirm a deletion. Same limits as a sign-in code."""
    if not user.phone_number:
        raise HTTPException(status_code=400, detail="This account has no phone number to confirm with.")
    try:
        await otp.generate_and_send_otp(user.phone_number)
    except otp.OTPRateLimited as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    except otp.OTPSendFailed as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    return {"status": "sent"}
```

`wi_web_service/api/settings.py` line 117: `delete_account`

```python
@router.delete("", response_model=None)
async def delete_account(
    body: DeleteAccountRequest, response: Response, user: User = CurrentUser,
) -> dict[str, str]:
    """Deletes everything: revokes Google access and stops the Gmail watch,
    then the conversation history, the graph and every database row (see
    account_deletion.py). Needs the code from /delete-code (401 if wrong or
    expired). A failure returns 503 so the user can retry."""
    if not user.phone_number:
        raise HTTPException(status_code=400, detail="This account has no phone number to confirm with.")
    try:
        await otp.verify_otp(user.phone_number, body.code)
    except otp.OTPRateLimited as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    except otp.OTPInvalid as error:
        raise HTTPException(status_code=401, detail="Incorrect or expired code") from error
    try:
        await account_deletion.delete_account(user.id)
    except account_deletion.AccountDeletionFailed as error:
        logger.error("account deletion failed for user=%s", user.id, exc_info=True)
        raise HTTPException(status_code=503, detail="Could not delete your account right now. Please try again.") from error

    clear_session_cookie(response)
    return {"status": "deleted"}
```

## Sign-in codes

Random 6-digit code from `secrets`, stored only as an HMAC, 5-minute expiry, single use, dropped after 5 wrong guesses, rate limited (1.1.1, 1.3.x).

`wi_web_service/auth/otp.py` line 57: `_new_code`

```python
def _new_code() -> str:
    return f"{secrets.randbelow(10 ** CODE_LENGTH):0{CODE_LENGTH}d}"
```

`wi_web_service/auth/otp.py` line 61: `generate_and_send_otp`

```python
async def generate_and_send_otp(raw_phone_number: str) -> None:
    """Sends the code as a real WhatsApp message - raises OTPSendFailed if
    that send itself fails (e.g. the number has no WhatsApp, or a Meta
    API outage), rather than silently reporting success. Returns nothing -
    the code is never handed back to the caller (see module docstring for
    why that made the whole scheme cosmetic).
    """
    phone_number = normalize_phone_number(raw_phone_number)

    allowed = await check_and_increment(
        f"otp_send:{phone_number}", MAX_SENDS_PER_HOUR, 3600
    )
    if not allowed:
        logger.info("OTP send rate limit hit for %s", phone_number)
        raise OTPRateLimited("Too many codes requested for this number. Please wait a while and try again.")

    code = _new_code()
    await store.current().save_code(phone_number, code, _now() + CODE_TTL)
    # Meta's Send API expects digits only, no leading "+" - matches the
    # format every inbound from_number already arrives in throughout this
    # codebase; normalize_phone_number always adds "+" for E.164 storage/
    # comparison, so strip it back off just for this one call.
    to_number = phone_number.lstrip("+")
    result = await asyncio.to_thread(
        _whatsapp_client.send_otp_template, to_number, "wi_otp_v1", "en", code,
    )
    if not isinstance(result, Sent):
        logger.error("OTP WhatsApp send failed for %s: %r", phone_number, result)
        raise OTPSendFailed("Could not send the code over WhatsApp - please try again in a moment.")
```

`wi_web_service/auth/otp.py` line 92: `verify_otp`

```python
async def verify_otp(raw_phone_number: str, submitted_code: str) -> None:
    phone_number = normalize_phone_number(raw_phone_number)

    allowed = await check_and_increment(
        f"otp_verify:{phone_number}", MAX_VERIFY_ATTEMPTS_PER_HOUR, 3600
    )
    if not allowed:
        logger.info("OTP verify rate limit hit for %s", phone_number)
        raise OTPRateLimited("Too many incorrect attempts. Please wait a while, or request a new code.")

    outcome = await store.current().check_code(phone_number, submitted_code.strip(), _now())
    if outcome == "ok":
        return
    # Failed sign-ins are security events (ASVS 7.2.1); the logger masks
    # the phone number (wi_common.utils.pii).
    logger.warning("OTP verify failed for %s", phone_number)
    raise OTPInvalid("Incorrect or expired code")
```

`wi_web_service/auth/store.py` line 33: `key_hash`

```python
def key_hash(value: str) -> str:
    secret = get_settings().session.otp_secret_key.encode("utf-8")
    return hmac.new(secret, value.encode("utf-8"), hashlib.sha256).hexdigest()
```

`wi_web_service/auth/store.py` line 49: `PostgresStore`

```python
class PostgresStore:
    async def hit(self, key: str, limit: int, window_seconds: int) -> bool:
        """Counts one hit; True while the window's count is within limit."""
        now = _now()
        resets_at = now + timedelta(seconds=window_seconds)
        expired = AuthRateLimit.resets_at <= now
        statement = insert(AuthRateLimit).values(key_hash=key_hash(key), count=1, resets_at=resets_at).on_conflict_do_update(
            index_elements=[AuthRateLimit.key_hash],
            set_={
                "count": case((expired, 1), else_=AuthRateLimit.count + 1),
                "resets_at": case((expired, resets_at), else_=AuthRateLimit.resets_at),
            },
        ).returning(AuthRateLimit.count)
        async with db_manager.session() as session:
            count = (await session.execute(statement)).scalar_one()
            if random.randrange(_PURGE_EVERY) == 0:  # noqa: S311 - housekeeping, not security
                await session.execute(delete(AuthRateLimit).where(AuthRateLimit.resets_at <= now))
        return int(count) <= limit

    async def save_code(self, phone: str, code: str, expires_at: datetime) -> None:
        """The phone's one live code: a new code replaces the previous one."""
        values = {"phone_hash": key_hash(phone), "code_hash": key_hash(f"{phone}:{code}"),
                  "expires_at": expires_at, "attempts": 0}
        statement = insert(AuthLoginCode).values(**values).on_conflict_do_update(
            index_elements=[AuthLoginCode.phone_hash],
            set_={k: v for k, v in values.items() if k != "phone_hash"},
        )
        async with db_manager.session() as session:
            await session.execute(statement)
            if random.randrange(_PURGE_EVERY) == 0:  # noqa: S311 - housekeeping, not security
                await session.execute(delete(AuthLoginCode).where(AuthLoginCode.expires_at <= _now()))

    async def check_code(self, phone: str, code: str, now: datetime) -> CodeCheck:
        """"ok" (and the code is gone: single use), "wrong", or "missing"
        (none sent, expired, or used up)."""
        async with db_manager.session() as session:
            row = (await session.execute(
                select(AuthLoginCode).where(AuthLoginCode.phone_hash == key_hash(phone)).with_for_update()
            )).scalar_one_or_none()
            if row is None:
                return "missing"
            if row.expires_at <= now:
                await session.delete(row)
                return "missing"
            if hmac.compare_digest(row.code_hash, key_hash(f"{phone}:{code}")):
                await session.delete(row)
                return "ok"
            row.attempts += 1
            if row.attempts >= MAX_CODE_ATTEMPTS:
                await session.delete(row)
            return "wrong"

    async def use_token(self, token: str, expires_at: datetime) -> bool:
        """True the first time `token` is used, False ever after."""
        statement = insert(AuthUsedToken).values(token_hash=key_hash(token), expires_at=expires_at).on_conflict_do_nothing(
            index_elements=[AuthUsedToken.token_hash],
        ).returning(AuthUsedToken.token_hash)
        async with db_manager.session() as session:
            first = (await session.execute(statement)).scalar_one_or_none() is not None
            if random.randrange(_PURGE_EVERY) == 0:  # noqa: S311 - housekeeping, not security
                await session.execute(delete(AuthUsedToken).where(AuthUsedToken.expires_at <= _now()))
        return first
```

## Single-use sign-in links

The token is in the link's #fragment, never the URL path or query (2.1.1). Opening the link sends no token; the page posts it, and the POST uses it once (1.3.2).

`wi_super_root/agent/tools/user/connections/google.py` line 111: `build_connect_link`

```python
async def build_connect_link(user_id: uuid.UUID) -> str:
    """Mints a stateless, signed connect link (wi_common.utils.
    whatsapp_signing - no database write at all) and builds the real,
    clickable URL for it - the one place that knows the URL shape
    (wi_web_service's GET /connect/whatsapp, token in the #fragment). Used for the
    plain-text fallback below and by connector_tool.py's connect_account.
    """
    token = _mint_connect_token(user_id)
    base_url = get_settings().app.web_service_url.rstrip("/")
    # The token goes in the #fragment, never the path or query: browsers
    # don't send a fragment to any server, so it can't reach access logs,
    # proxies or a Referer header (CASA 2.1.1). The page reads it and POSTs it.
    return f"{base_url}/connect/whatsapp#{token}"
```

`wi_web_service/ui.py` line 53: `render_continue_page`

```python
def render_continue_page(action: str, title: str, message: str, expired: str) -> str:
    """The page a one-time WhatsApp link opens. The token is in the link's
    #fragment, which the browser never sends to us (CASA 2.1.1): this
    script copies it into the form, removes it from the address bar, and
    the Continue button POSTs it. Opening the page uses nothing, so a link
    preview or prefetch can't spend the link (CASA 1.3.2)."""
    return _page(f"""
<h1>{escape(title)}</h1>
<p>{escape(message)}</p>
<form method="post" action="{escape(action)}" id="link-form">
<input type="hidden" name="token" id="link-token" value="">
<button class="btn btn-primary" type="submit">Continue</button>
</form>
<p class="error" id="link-missing" hidden>{escape(expired)}</p>
<script>
(function () {{
  var token = '';
  try {{ token = decodeURIComponent(window.location.hash.slice(1)); }} catch (e) {{ token = ''; }}
  history.replaceState(null, '', window.location.pathname);
  if (!token) {{
    document.getElementById('link-form').hidden = true;
    document.getElementById('link-missing').hidden = false;
    return;
  }}
  document.getElementById('link-token').value = token;
}})();
</script>
""")
```

`wi_web_service/main.py` line 192: `_use_link_token`

```python
async def _use_link_token(purpose: str, token: str) -> uuid.UUID | None:
    """The user a one-time WhatsApp link signs in, or None if it's invalid,
    expired or already used. Each link works once (CASA 1.3.2): the first
    use is recorded until the token would have expired anyway."""
    user_id = verify_whatsapp_token(purpose, token)
    expiry = whatsapp_token_expires_at(token)
    if user_id is None or expiry is None:
        return None
    if not await store.current().use_token(f"{purpose}:{token}", expiry):
        logger.warning("one-time link reused", extra={"purpose": purpose})
        return None
    return user_id
```

`wi_web_service/main.py` line 206: `GET /connect/whatsapp`

```python
@app.get("/connect/whatsapp", response_class=HTMLResponse, response_model=None)
async def connect_from_whatsapp_page() -> HTMLResponse:
    """A signed link minted by wi_super_root (wi_common.security.
    whatsapp_signing) and sent over WhatsApp as /connect/whatsapp#<token>.
    The token never reaches this server on a GET - it is in the #fragment
    (CASA 2.1.1). The page only shows a Continue button that POSTs it, so a
    WhatsApp link preview or a browser prefetch can't spend it."""
    return HTMLResponse(ui.render_continue_page(
        "/connect/whatsapp", "Connect Google to Wi",
        "Continue to sign in and choose what Wi can read.", _EXPIRED_CONNECT_LINK,
    ))
```

`wi_web_service/main.py` line 222: `POST /connect/whatsapp`

```python
@app.post("/connect/whatsapp", response_class=HTMLResponse, response_model=None)
async def connect_from_whatsapp(token: str = Form(...)) -> HTMLResponse | RedirectResponse:
    """Uses the link once: issues a session for that user with no OTP step
    (Meta already proved phone ownership by delivering the message), then
    goes straight into the Google consent flow."""
    user_id = await _use_link_token("connect", token)
    if user_id is None:
        return HTMLResponse(ui.render_error_page(_EXPIRED_CONNECT_LINK), status_code=400)
    redirect_response = _redirect_to_google_consent(",".join(AVAILABLE_SOURCES), onboarding_user_id=user_id)
    redirect_response.status_code = 303          # POST -> GET at Google
    # Must set the session cookie on THIS SAME response object - setting
    # it on a different Response instance gets silently dropped.
    issue_session_cookie(redirect_response, user_id)
    return redirect_response
```

## OAuth

Authorization Code flow with PKCE, random `state` checked on the callback, `redirect_uri` fixed in configuration (3.2.1, 3.2.2).

`wi_web_service/auth/oauth.py` line 39: `generate_state`

```python
def generate_state() -> str:
    """A random, unguessable value the caller stores (e.g. in a cookie) and
    compares against what Google echoes back, to rule out CSRF."""
    return secrets.token_urlsafe(32)
```

`wi_common/google/oauth.py` line 204: `get_authorization_url`

```python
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
            prompt='consent',
        )
        return authorization_url, flow.code_verifier
```

`wi_web_service/main.py` line 271: `google_callback`

```python
@app.get("/auth/callback", response_class=HTMLResponse, response_model=None)
async def google_callback(
    request: Request,
    background_tasks: BackgroundTasks,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> HTMLResponse | RedirectResponse:
    if error:
        return HTMLResponse(ui.render_error_page(f"Google returned an error: {error}"), status_code=400)
    if not code or not state:
        return HTMLResponse(ui.render_error_page("Missing code or state"), status_code=400)

    expected_state = request.cookies.get(STATE_COOKIE)
    if not expected_state or state != expected_state:
        return HTMLResponse(ui.render_error_page("Invalid or expired OAuth state"), status_code=400)

    sources_raw = request.cookies.get(SOURCES_COOKIE, ",".join(AVAILABLE_SOURCES))
    sources: list[str] = [s.strip() for s in sources_raw.split(",") if s.strip()]
    code_verifier = request.cookies.get(PKCE_VERIFIER_COOKIE)

    onboarding_user_id_raw = request.cookies.get(ONBOARDING_USER_ID_COOKIE)
    onboarding_user_id = uuid.UUID(onboarding_user_id_raw) if onboarding_user_id_raw else None

    settings = get_data_access_settings()
    try:
        connection, is_new = await oauth.complete_connection(
            code, settings.google.redirect_uri, sources, code_verifier, onboarding_user_id
        )
    except ValueError as error:
        return HTMLResponse(ui.render_error_page(str(error)), status_code=400)

    # Lets a WhatsApp-first user come back to a normal WhatsApp reply
    # instead of a dead-end webpage - see api/google_connected.py's
    # notify_google_connected docstring. Every successful connection
    # (new or reconnect). Backgrounded so it never holds up this redirect.
    background_tasks.add_task(notify_google_connected, str(connection.user_id))

    # Gmail push is the only ingestion path: registering the watch is what
    # starts it, and on a first connect it also queues the initial
    # catch-up sync (last INGESTION_GMAIL_CATCHUP_DAYS). Every connect,
    # new or reconnect - watch() is idempotent. Backgrounded, best-effort.
    if "gmail" in sources:
        background_tasks.add_task(register_gmail_watch, str(connection.user_id))

    # The only caller (GET /api/connectors/google/connect) always requires
    # a session, so this is normally true - the one gap is the session
    # cookie expiring during the round trip to Google and back, in which
    # case there's nowhere useful to land but /login.
    if await get_signed_in_user_or_none(request) is not None:
        return RedirectResponse("/workspace", status_code=303)
    return RedirectResponse("/login", status_code=303)
```

## CSRF

Cross-site state-changing requests are refused on top of SameSite=Lax cookies (3.1.5).

`wi_common/security/service_auth.py` line 97: `cross_site_refused`

```python
def cross_site_refused(request: Request) -> bool:
    """Anti-CSRF on top of the SameSite=Lax session cookie (CASA 3.1.5): a
    state-changing request (POST, PATCH, DELETE, ...) a browser sends from
    another site is refused. Browsers say where a request came from in
    Sec-Fetch-Site (and Origin); allowed are our own origin, a direct
    navigation ("none") and the CORS allowlist. Server-to-server callers
    (webhooks, our own services) send neither header and are unaffected;
    they have their own authentication. This decides nothing about who
    the caller is (CASA 6.3.1) - it only refuses a forged browser request."""
    if request.method in _SAFE_METHODS:
        return False
    fetch_site = request.headers.get("sec-fetch-site")
    origin = request.headers.get("origin")
    if fetch_site in ("same-origin", "none"):
        return False
    if origin:
        if origin in get_settings().security.cors_origins:
            return False
        own_host = request.headers.get("host", "")
        return origin.split("://", 1)[-1] != own_host
    # No Origin: only a cross-site browser request says so, via Sec-Fetch-Site.
    return fetch_site in ("cross-site", "same-site")
```

## Access control

Service-token check (constant time, fails closed) and per-user ownership checks (3.1.1-3.1.4).

`wi_common/security/service_auth.py` line 31: `service_token_ok`

```python
def service_token_ok(presented: str | None) -> bool:
    expected = get_settings().security.internal_service_token
    if not expected:
        return _is_development()
    if not presented:
        return False
    return hmac.compare_digest(presented.encode(), expected.encode())
```

`wi_common/security/service_auth.py` line 40: `require_service_token`

```python
async def require_service_token(x_service_token: str | None = Header(default=None)) -> None:
    """FastAPI dependency for internal/admin routes."""
    if not service_token_ok(x_service_token):
        raise HTTPException(status_code=401, detail="unauthorized")
```

`wi_web_service/api/circle.py` line 150: `get_person`

```python
@router.get("/person/{person_id}", response_model=None)
async def get_person(person_id: str, user: User = CurrentUser) -> dict[str, Any]:
    async with db_manager.session() as session:
        effective_user_id = await resolve_circle_user_id(session, user.id)
        detail = await person_detail(session, effective_user_id, person_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Person not found")
    return detail
```

`wi_web_service/api/circle.py` line 164: `set_circle`

```python
@router.post("/person/{person_id}/circle", response_model=None)
async def set_circle(person_id: str, body: SetCircleRequest, user: User = CurrentUser) -> dict[str, Any] | None:
    if body.circle not in CIRCLE_META:
        raise HTTPException(status_code=400, detail=f"circle must be one of {list(CIRCLE_META)}")
    async with db_manager.session() as session:
        effective_user_id = await resolve_circle_user_id(session, user.id)
        person = await session.get(ExpertisePerson, person_id)
        if person is None or person.user_id != effective_user_id:
            raise HTTPException(status_code=404, detail="Person not found")
        person.circle_override = body.circle
        await session.flush()
        detail = await person_detail(session, effective_user_id, person_id)
    return detail
```

`wi_web_service/circle/serialize.py` line 345: `person_detail`

```python
async def person_detail(session: AsyncSession, user_id: uuid.UUID, person_id: str) -> JSONObject | None:
    person = await session.get(ExpertisePerson, person_id)
    if person is None or person.user_id != user_id:
        return None
    relationship = person.relationship or {}
    circle = circle_for_person(relationship, person.circle_override)
    on_wi_ids = await _on_wi_ids(session, [person])
    disputed = await disputed_claim_ids(session, user_id)

    scores_result = await session.execute(
        select(ExpertisePersonTopicScore, ExpertiseTopic.label)
        .join(ExpertiseTopic, ExpertiseTopic.id == ExpertisePersonTopicScore.topic_id)
        .where(ExpertisePersonTopicScore.user_id == user_id, ExpertisePersonTopicScore.person_id == person_id)
        .order_by(ExpertisePersonTopicScore.expertise_score.desc())
    )
    topics: list[JSONObject] = []
    for score, label in scores_result.all():
        is_disputed = score_is_disputed(score, disputed)
        sentence, confidence = ("", 0.0) if is_disputed else await _claim_sentence(
            session, person.name, label, score.claim_ids or [],
        )
        topics.append({
            "topic_id": score.topic_id,
            "topic": label,
            "kind": EXPERTISE_KIND_LABEL.get(score.expertise_kind, score.expertise_kind),
            "score": round(score.expertise_score, 2) if not is_disputed else None,
            "disputed": is_disputed,
            "claim": sentence,
            "confidence": round(confidence or score.confidence, 2),
            "signals": [
                {"label": "Direct evidence", "value": round(score.direct_evidence_score, 2)},
                {"label": "Peer evidence", "value": round(score.peer_evidence_score, 2)},
                {"label": "Public evidence", "value": round(score.public_evidence_score, 2)},
                {"label": "Source diversity", "value": round(score.source_diversity_score, 2)},
                {"label": "Recency", "value": round(score.recency_score, 2)},
            ],
            "evidence": await _evidence_for_claims(session, score.claim_ids or []),
            "evidence_count": score.evidence_count,
        })

    known_ids = person.known_person_ids or []
    knows: list[JSONObject] = []
    if known_ids:
        result = await session.execute(
            select(ExpertisePerson).where(ExpertisePerson.id.in_(known_ids), ExpertisePerson.user_id == user_id)
        )
        knows = [
            {"id": k.id, "name": k.name, "initial": _initial(k.name),
             "circle": circle_for_person(k.relationship or {}, k.circle_override)}
            for k in result.scalars().all()
        ]

    return {
        "id": person.id,
        "name": person.name,
        "initial": _initial(person.name),
        "role": RELATIONSHIP_TYPE_LABEL.get(relationship.get("type") or "", "Contact"),
        "circle": circle,
        "circle_label": CIRCLE_META[circle]["label"],
        "circle_source": "Set by you" if person.circle_override else "Detected by Wi from your conversations",
        "on_wi": person.id in on_wi_ids,
        "dormant": (_days_since(relationship.get("last_interaction_at")) or 0) > 180,
        "tie": round(relationship.get("relationship_strength", 0.0), 2),
        "tie_label": tie_label(relationship.get("relationship_strength", 0.0)),
        "last_contact": relative_time(relationship.get("last_interaction_at")),
        "channels": ", ".join(c.title() for c in relationship.get("channels_used", [])),
        "topics": topics,
        "knows": knows,
    }
```

## IDOR

Every lookup by id checks the session user's ownership and returns 404 otherwise; see `set_circle` and `person_detail` above (3.1.4).

## Cryptographic failures

Fernet authenticates before decrypting; failures stop the operation, are logged without key material, and the user sees a generic result (4.1.4).

`wi_common/security/encryption.py` line 23: `TokenEncryption`

```python
class TokenEncryption:
    """Encrypts/decrypts small JSON-serializable payloads (refresh tokens, etc.)."""

    def __init__(self) -> None:
        settings = get_settings()
        keys = settings.encryption.keys
        # The default is a valid key that is committed to git: outside
        # development, refuse to encrypt anything with it (CASA 1.2.1, 6.7.1).
        if settings.app.env != "development" and PLACEHOLDER_ENCRYPTION_KEY in keys:
            raise RuntimeError("ENCRYPTION_KEY must be set to a real key when APP_ENV is not 'development'")
        self._fernet = MultiFernet([Fernet(_to_fernet_key(key)) for key in keys])

    def encrypt(self, payload: dict[str, Any]) -> str:
        raw = json.dumps(payload).encode("utf-8")
        return self._fernet.encrypt(raw).decode("utf-8")

    def decrypt(self, token: str) -> dict[str, Any]:
        raw = self._fernet.decrypt(token.encode("utf-8"))
        payload: dict[str, Any] = json.loads(raw.decode("utf-8"))
        return payload

    def rotate(self, token: str) -> str:
        """Re-encrypts a token under the current first key."""
        return self._fernet.rotate(token.encode("utf-8")).decode("utf-8")
```

`wi_common/google/oauth.py` line 285: `refresh_access_token`

```python
    async def refresh_access_token(
        self,
        connection_id: uuid.UUID,
        encrypted_refresh_token: str,
        scopes: list[str],
    ) -> RefreshedGoogleToken | None:
        """Refresh access token using the connection's own granted scopes."""
        try:
            refresh_token = self.encryption.decrypt(encrypted_refresh_token)['refresh_token']

            creds = Credentials(
                token=None,
                refresh_token=refresh_token,
                token_uri="https://oauth2.googleapis.com/token",  # noqa: S106 - a public endpoint URL, not a secret
                client_id=self.settings.google.client_id,
                client_secret=self.settings.google.client_secret,
                scopes=scopes,
            )

            creds.refresh(Request())

            return {
                # A refresh() that returned without raising always sets token.
                'access_token': cast(str, creds.token),
                'refresh_token': creds.refresh_token,
                'expiry': creds.expiry.isoformat() if creds.expiry else None
            }
        except Exception:
            logger.exception("Token refresh failed for %s", connection_id)
            return None
```

## Secrets

Secrets come only from environment variables (Railway secret store); placeholder secrets are refused in production (6.7.1).

`wi_web_service/config/__init__.py` line 134: `Settings`

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app: AppConfig = AppConfig()
    meta_whatsapp: MetaWhatsAppConfig = MetaWhatsAppConfig()
    redis: RedisConfig = RedisConfig()
    session: SessionConfig = SessionConfig()
    admin: ServiceUrlsConfig = ServiceUrlsConfig()

    @model_validator(mode="after")
    def _require_real_secrets_outside_dev(self) -> "Settings":
        """Fails startup, rather than running insecurely, if a real
        deployment (APP_ENV != "development") ever forgets to set
        SESSION_SECRET_KEY / SESSION_OTP_SECRET_KEY - both defaults are
        placeholder strings committed to source control on a public repo,
        so silently accepting them in production would mean anyone can
        forge a session cookie or OTP code.
        """
        if self.app.env == "development":
            return self
        leaked = []
        if self.session.secret_key == _DEV_PLACEHOLDER_SECRET_KEY:
            leaked.append("SESSION_SECRET_KEY")
        if self.session.otp_secret_key == _DEV_PLACEHOLDER_OTP_SECRET_KEY:
            leaked.append("SESSION_OTP_SECRET_KEY")
        if leaked:
            raise RuntimeError(
                f"{' and '.join(leaked)} must be set to a real secret when APP_ENV "
                "is not 'development' - the default value is a known placeholder "
                "committed to source control."
            )
        return self
```
