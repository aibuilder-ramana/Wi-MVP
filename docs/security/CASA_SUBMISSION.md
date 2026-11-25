# CASA assessment: answers and evidence (Wi)

What to enter in TAC Security's CASA portal ("Submit CASA Assessment"), one block per
portal row. Each block gives:
- **Applicable:** the dropdown value;
- **Developer comment:** paste-ready text;

Written against the App Defense Alliance test guide (CASA / Web App profile:
<https://github.com/appdefensealliance/ASA-WG/tree/main/CASA>), whose pass criteria are noted where
they apply.

- **Prepared:** 2026-11-25, against production (`main` `21906ee`).
- **Application:** Wi, <https://beta.getwi.app>.
- **Evidence files:** in `docs/security/casa-evidence/`.

**DAST rows (🔍):** TAC Security's DAST scanner tests them; the ADA questionnaire says the scan "must
be provided by Lab for Google OAuth Program". They need a developer comment only, no upload.

**Keep the app stable during the assessment.** Don't change login, sessions, cookies or public pages
until the tester has finished, so what they test matches these answers.

---

## Quick links: all 48 portal rows

Click a requirement to jump to its answer. S.No matches the portal.

| S.No | Req | Applicable | Upload | Answer |
|---|---|---|---|---|
| 1 | 1.1.1 | Yes | CASA_1.1.1_rate_limit_evidence.txt | [Open 1.1.1](#111-authentication-is-resistant-to-brute-force-attacks) |
| 2 | 1.1.2 | No | Nothing (N/A) | [Open 1.1.2](#112-system-generated-initial-passwords-or-activation-codes) |
| 3 | 1.1.3 | No | Nothing (N/A) | [Open 1.1.3](#113-passwords-stored-resistant-to-offline-attacks) |
| 4 | 1.2.1 | Yes | Nothing required (comment is the description) | [Open 1.2.1](#121-default-credentials-not-present-on-public-interfaces) |
| 5 | 1.3.1 | Yes | Nothing required (comment is the description) | [Open 1.3.1](#131-out-of-band-verifier-expires-in-a-reasonable-timeframe) |
| 6 | 1.3.2 | Yes | Nothing required (comment is the description) | [Open 1.3.2](#132-out-of-band-verifier-only-used-once) |
| 7 | 1.3.3 | Yes | Nothing required (comment is the description) | [Open 1.3.3](#133-out-of-band-verifier-is-securely-random) |
| 8 | 1.3.4 | Yes | CASA_1.1.1_rate_limit_evidence.txt | [Open 1.3.4](#134-out-of-band-verifier-resistant-to-brute-force) |
| 9 | 2.1.1 | Yes | Nothing: DAST scanner | [Open 2.1.1](#211--no-passwords-or-session-tokens-in-url-parameters) |
| 10 | 2.2.1 | Yes | CASA_code_evidence.md | [Open 2.2.1](#221-logout-invalidates-sessions) |
| 11 | 2.2.2 | No | Nothing (N/A) | [Open 2.2.2](#222-terminate-other-sessions-after-password-change) |
| 12 | 2.2.3 | Yes | CASA_code_evidence.md | [Open 2.2.3](#223-non-revocable-stateless-tokens-expire-within-24-hours) |
| 13 | 2.3.1 | Yes | Nothing: DAST scanner | [Open 2.3.1](#231--cookie-session-tokens-have-secure) |
| 14 | 2.3.2 | Yes | Nothing: DAST scanner | [Open 2.3.2](#232--cookie-session-tokens-have-httponly) |
| 15 | 2.3.3 | Yes | CASA_code_evidence.md | [Open 2.3.3](#233-session-tokens-instead-of-static-api-secrets) |
| 16 | 2.3.4 | Yes | Nothing: DAST scanner | [Open 2.3.4](#234--stateless-tokens-protected-against-tampering) |
| 17 | 2.4.1 | Yes | CASA_code_evidence.md | [Open 2.4.1](#241-re-authentication-before-sensitive-changes) |
| 18 | 3.1.1 | Yes | CASA_code_evidence.md | [Open 3.1.1](#311--312--313-access-control-one-description-for-all-three) |
| 19 | 3.1.2 | Yes | CASA_code_evidence.md | [Open 3.1.2](#311--312--313-access-control-one-description-for-all-three) |
| 20 | 3.1.3 | Yes | CASA_code_evidence.md | [Open 3.1.3](#311--312--313-access-control-one-description-for-all-three) |
| 21 | 3.1.4 | Yes | CASA_code_evidence.md | [Open 3.1.4](#314-idor-protection) |
| 22 | 3.1.5 | Yes | Nothing: DAST scanner | [Open 3.1.5](#315--anti-csrf) |
| 23 | 3.1.6 | Yes | Nothing: DAST scanner | [Open 3.1.6](#316--directory-browsing-disabled) |
| 24 | 3.2.1 | Yes | CASA_code_evidence.md | [Open 3.2.1](#321-only-secure-oauth-20-flows) |
| 25 | 3.2.2 | Yes | CASA_code_evidence.md | [Open 3.2.2](#322-oauth-redirect_uri-and-state-validated) |
| 26 | 3.3.1 | Yes | 2 screenshots: Grafana login, Google 2-Step (you) | [Open 3.3.1](#331-admin-interfaces-use-mfa) |
| 27 | 4.1.1 | Yes | SSL Labs PDF (you) | [Open 4.1.1](#411-tls-for-all-connections-tls-12) |
| 28 | 4.1.2 | Yes | SSL Labs PDF (you) | [Open 4.1.2](#412-trusted-tls-certificates) |
| 29 | 4.1.3 | Yes | Nothing required (comment is the description) | [Open 4.1.3](#413-no-weak-cryptography) |
| 30 | 4.1.4 | Yes | CASA_code_evidence.md | [Open 4.1.4](#414-crypto-modules-fail-securely) |
| 31 | 5.1.1 | Yes | Nothing: DAST scanner | [Open 5.1.1](#511--http-parameter-pollution) |
| 32 | 5.1.2 | Yes | Nothing: DAST scanner | [Open 5.1.2](#512--redirects-limited-to-allowlisted-urls) |
| 33 | 5.1.3 | Yes | Nothing: DAST scanner | [Open 5.1.3](#513--no-eval--dynamic-code-execution) |
| 34 | 5.1.4 | Yes | Nothing: DAST scanner | [Open 5.1.4](#514--template-injection) |
| 35 | 5.1.5 | Yes | Nothing: DAST scanner | [Open 5.1.5](#515--ssrf) |
| 36 | 5.1.6 | Yes | Nothing: DAST scanner | [Open 5.1.6](#516--xpath--xml-injection) |
| 37 | 5.1.7 | Yes | Nothing: DAST scanner | [Open 5.1.7](#517--xss) |
| 38 | 5.1.8 | Yes | Nothing: DAST scanner | [Open 5.1.8](#518--database-injection) |
| 39 | 5.1.9 | Yes | Nothing: DAST scanner | [Open 5.1.9](#519--os-command-injection) |
| 40 | 5.1.10 | Yes | Nothing: DAST scanner | [Open 5.1.10](#5110--lfi--rfi) |
| 41 | 5.2.1 | No | Nothing (N/A) | [Open 5.2.1](#521-malicious-file-uploads) |
| 42 | 6.1.1 | Yes | CASA_6.1.1_dependency_scan.txt | [Open 6.1.1](#611-no-components-with-known-exploitable-vulnerabilities) |
| 43 | 6.2.1 | Yes | Nothing: DAST scanner | [Open 6.2.1](#621--debug-modes-disabled) |
| 44 | 6.3.1 | Yes | Nothing: DAST scanner | [Open 6.3.1](#631--origin-header-not-used-for-access-control) |
| 45 | 6.4.1 | Yes | Cloudflare DNS export (you) | [Open 6.4.1](#641-not-susceptible-to-subdomain-takeover) |
| 46 | 6.5.1 | Yes | CASA_6.5.1_login_log_sample.txt | [Open 6.5.1](#651-no-credentials-or-payment-details-in-logs) |
| 47 | 6.6.1 | Yes | Nothing required (comment is the description) | [Open 6.6.1](#661-browser-storage-cleared-on-logout) |
| 48 | 6.7.1 | Yes | CASA_code_evidence.md | [Open 6.7.1](#671-server-side-secrets-stored-securely) |

---

## Evidence checklist

| # | File | For | Who |
|---|---|---|---|
| E1 | `casa-evidence/CASA_1.1.1_rate_limit_evidence.txt`: the live login-code limit, 11th attempt refused | 1.1.1, 1.3.4 | Ready |
| E2 | `casa-evidence/CASA_6.5.1_login_log_sample.txt`: production log of a real login | 6.5.1 | Ready |
| E3 | `casa-evidence/CASA_6.1.1_dependency_scan.txt`: dependency scan of all 5 services | 6.1.1 | Ready |
| E4 | `casa-evidence/CASA_code_evidence.md`: code snippets for sessions, logout, re-authentication, OAuth, crypto, CSRF, IDOR | 2.2.1, 2.2.3, 2.3.3, 2.4.1, 3.1.x, 3.2.x, 4.1.4 | Ready |
| E5 | **Qualys SSL Labs PDF** for `beta.getwi.app`. Already scanned 2026-11-25: **A+** on all 4 endpoints (`casa-evidence/CASA_4.1_ssllabs_summary.txt`) | 4.1.1, 4.1.2 | **You:** open <https://www.ssllabs.com/ssltest/analyze.html?d=beta.getwi.app>, wait for the result, print the page to PDF |
| E6 | **Cloudflare DNS export** for getwi.app | 6.4.1 | **You:** Cloudflare, getwi.app, DNS, Records, Export (zone file), or a screenshot of the records list |
| E7 | **Screenshots of Grafana MFA:** (a) Grafana's login page showing only "Sign in with Google"; (b) Google Account, Security, 2-Step Verification ON for the admin account | 3.3.1 | **You** |
| E8 | **Screenshot of the login flow:** beta.getwi.app/login phone entry, the WhatsApp message with the code, the code entry | 1.1.1 (optional), 1.3.x | **You** (optional but helpful) |

---

## 1. Authentication

**External authentication services (used by several rows below):**
- **Users have no passwords.** They sign in with a phone number and a one-time code delivered by
  WhatsApp through Meta's WhatsApp Cloud API. The code is generated, stored and checked by Wi's own
  service (proprietary).
- **Google OAuth 2.0 and Swiggy OAuth 2.0** are used only to connect those accounts (Gmail and
  Calendar read access, food ordering), not to sign in to Wi.
- **The monitoring console (Grafana)** signs in with Google.

### 1.1.1 Authentication is resistant to brute force attacks
- **Applicable:** Yes
- **Upload:** [CASA_1.1.1_rate_limit_evidence.pdf](https://github.com/aibuilder-ramana/Wi-MVP/raw/docs/casa-submission/docs/security/casa-evidence/pdf/CASA_1.1.1_rate_limit_evidence.pdf) (live test: the 11th wrong code is refused with HTTP 429). The row asks for *screenshots* of the controls in action: if the portal wants an image, open that file and screenshot it. Optional: a screenshot of the login page asking for the WhatsApp code.
- **Developer comment:**
> **External services:** none for sign-in; Wi's own passwordless login (codes delivered by Meta
> WhatsApp Cloud API). Google and Swiggy OAuth only connect data sources.
>
> **Password policy:** not applicable. Wi has no passwords: users sign in with a one-time code sent to
> their WhatsApp number.
>
> **Anti-automation controls**, all server-side and kept in Postgres, so they hold across every server
> replica and restart:
> 1. **Verification:** at most 10 code checks per phone number per hour. The 11th returns HTTP 429.
>    This meets ADA's limit of no more than 100 failed attempts per account per hour.
> 2. **Each code:** dropped after 5 wrong guesses; the user has to request a new one.
> 3. **Codes sent:** at most 5 per phone number per hour.
> 4. **Per IP:** at most 30 requests per minute to any unauthenticated endpoint.
> 5. **Expiry:** each code expires after 5 minutes and works once.
> 6. **Logging:** every failed attempt is logged as a security event, with the phone number masked.
>
> Attached: a live capture against production where the 11th wrong attempt for one number is refused
> with HTTP 429.

### 1.1.2 System generated initial passwords or activation codes
- **Applicable:** No
- **Upload:** **Nothing** (Applicable = No).
- **Developer comment:**
> Not applicable. Wi generates no initial passwords or activation codes: there are no passwords, and
> accounts need no activation. The only code Wi generates is the sign-in one-time code sent over
> WhatsApp, an out-of-band verifier covered under 1.3.1–1.3.4. It is random, 6 digits, valid 5
> minutes, single use, and can never become a long-term credential.

### 1.1.3 Passwords stored resistant to offline attacks
- **Applicable:** No
- **Upload:** **Nothing** (Applicable = No).
- **Developer comment:**
> Not applicable. Wi stores no passwords; sign-in is passwordless (a one-time code over WhatsApp). The
> one-time codes themselves are never stored: only an HMAC-SHA256 of each code is kept, keyed with a
> 256-bit server secret, and deleted when the code is used or expires.

### 1.2.1 Default credentials not present on public interfaces
- **Applicable:** Yes
- **Upload:** **Nothing required**: the developer comment is the written description the row asks for. Optional: the Grafana login screenshot from 3.3.1, showing there is no password login.
- **Developer comment:**
> Wi has no default accounts or credentials on any publicly exposed interface:
> - The user-facing app has no username/password accounts at all.
> - The monitoring console (Grafana) has password login switched off completely (form, API and basic
>   authentication); its only administrator signs in with Google, MFA enforced. Its configured admin
>   password is a random value, not a default, and can't be used to sign in.
> - In production, a service refuses to start if a committed placeholder secret is still configured.

### 1.3.1 Out of band verifier expires in a reasonable timeframe
- **Applicable:** Yes
- **Upload:** **Nothing required**: the developer comment is the written description the row asks for. Optional: a screenshot of the WhatsApp message with a login code (it states the code expires in 5 minutes). Cover the code digits.
- **Developer comment:**
> **External services:** none; Wi's own one-time code, delivered by Meta's WhatsApp Cloud API.
>
> **Expiry:** each sign-in code is valid for 5 minutes from when it's sent; the expiry time is stored
> with it. The WhatsApp authentication template tells the user the same 5 minutes. Requesting a new
> code replaces the previous one immediately. An expired code is refused and deleted. ADA's limit for
> MFA verifiers is 30 minutes.

### 1.3.2 Out of band verifier only used once
- **Applicable:** Yes
- **Upload:** **Nothing required**: the developer comment is the written description the row asks for. Optional: [CASA_code_evidence.pdf](https://github.com/aibuilder-ramana/Wi-MVP/raw/docs/casa-submission/docs/security/casa-evidence/pdf/CASA_code_evidence.pdf), section **"Sign-in codes"** and **"Single-use sign-in links"**.
- **Developer comment:**
> **External services:** none (as above).
>
> **Sign-in codes:**
> - One live code per phone number, stored as an HMAC in Postgres.
> - On the first successful check the code is deleted in the same transaction (row lock), so it
>   can't be used twice.
> - It's also deleted after 5 wrong guesses, on expiry, or when a new code is requested.
>
> **One-time sign-in links** sent over WhatsApp (connecting Google or Swiggy):
> - Opening a link only shows a "Continue" page.
> - The token is used by the POST, and recorded as used (a unique HMAC row) until it would have
>   expired, so a second use is refused.
> - A link preview or prefetch can't use it up.

### 1.3.3 Out of band verifier is securely random
- **Applicable:** Yes
- **Upload:** **Nothing required**: the developer comment is the written description the row asks for. Optional: [CASA_code_evidence.pdf](https://github.com/aibuilder-ramana/Wi-MVP/raw/docs/casa-submission/docs/security/casa-evidence/pdf/CASA_code_evidence.pdf), section **"Sign-in codes"** (`_new_code` uses `secrets.randbelow`).
- **Developer comment:**
> **External services:** none (as above).
>
> **Algorithm:** each code is `secrets.randbelow(10**6)`, formatted as 6 digits.
> - `secrets` is Python's CSPRNG (the OS random source).
> - Codes are independent of the phone number and of time; asking again gives a new random code.
> - Only an HMAC-SHA256 of the code is stored.
>
> One-time link tokens are signed with HMAC-SHA256 using a 256-bit server secret.

### 1.3.4 Out of band verifier resistant to brute force
- **Applicable:** Yes
- **Upload:** [CASA_1.1.1_rate_limit_evidence.pdf](https://github.com/aibuilder-ramana/Wi-MVP/raw/docs/casa-submission/docs/security/casa-evidence/pdf/CASA_1.1.1_rate_limit_evidence.pdf) (same file as 1.1.1).
- **Developer comment:**
> **External services:** none (as above).
>
> **Code strength:**
> - 6 random digits from a CSPRNG: about 19.9 bits, which ADA notes is typically enough for a
>   six-digit random number.
> - Because that's under 64 bits, rate limiting applies.
>
> **Rate limiting during code validation:**
> - 10 attempts per phone number per hour, then HTTP 429;
> - each code dropped after 5 wrong guesses;
> - 5 codes sent per number per hour;
> - 30 requests per minute per IP;
> - a 5-minute lifetime.
>
> The chance of guessing a code in its lifetime is at most 5 in 1,000,000. Attached: live capture of
> the limit.

## 2. Session management

### 2.1.1 🔍 No passwords or session tokens in URL parameters
- **Applicable:** Yes
- **Upload:** **Nothing.** TAC Security's DAST scanner tests this row. Just paste the comment.
- **Developer comment:**
> - **Sessions:** the session token is only ever in an HttpOnly, Secure cookie, never in a URL.
> - **Passwords:** there are none.
> - **Sign-in code and phone number:** sent only in POST bodies.
> - **APIs:** internal service APIs authenticate with a header (`X-Service-Token`), never a query
>   parameter.
> - **Links:** the one-time links sent over WhatsApp carry a short-lived single-use token in the path;
>   it is spent by a POST.
> - **Logs:** query strings and those path tokens are redacted from every log line and trace, in the
>   app and again in the telemetry collector.

### 2.2.1 Logout invalidates sessions
- **Applicable:** Yes
- **Upload:** [CASA_code_evidence.pdf](https://github.com/aibuilder-ramana/Wi-MVP/raw/docs/casa-submission/docs/security/casa-evidence/pdf/CASA_code_evidence.pdf), section **"Logout and session revocation"**.
- **Developer comment:**
> **Logout:** `POST /auth/logout` does two things:
> 1. Stamps `users.sessions_revoked_at = now()` on the server.
> 2. Clears the session cookie.
>
> **Every request:** loads the user and rejects any session token issued at or before that stamp. So
> logout ends the user's sessions on every device.
>
> **Expiry:** the token's `exp` is verified on every request, so an expired session is refused
> server-side.
>
> **Other:** Wi issues no refresh tokens. Deleting the account also ends all sessions.

### 2.2.2 Terminate other sessions after password change
- **Applicable:** No
- **Upload:** **Nothing** (Applicable = No).
- **Developer comment:**
> Not applicable. Wi has no passwords, so there is no password change or reset (sign-in is a one-time
> code sent to the user's WhatsApp). Signing out ends all of the user's sessions on every device
> (2.2.1). Google and Swiggy connections are not used for sign-in.

### 2.2.3 Non-revocable stateless tokens expire within 24 hours
- **Applicable:** Yes
- **Upload:** [CASA_code_evidence.pdf](https://github.com/aibuilder-ramana/Wi-MVP/raw/docs/casa-submission/docs/security/casa-evidence/pdf/CASA_code_evidence.pdf), section **"Session token"** (shows `exp` and the server-side revocation check).
- **Developer comment:**
> **Wi's session token is a signed JWT, but it is revocable, not stateless in the non-revocable
> sense:**
> - Every request reloads the user and refuses the token if it was issued before the user's
>   `sessions_revoked_at`, so sign-out or account deletion invalidates it immediately on the server.
> - Its `exp` is 30 days.
> - One-time sign-in links expire within 30 minutes and work once.
>
> Wi issues no non-revocable stateless tokens.

### 2.3.1 🔍 Cookie session tokens have Secure
- **Applicable:** Yes
- **Upload:** **Nothing.** TAC Security's DAST scanner tests this row. Just paste the comment.
- **Developer comment:**
> The session cookie (`wi_session`) and every OAuth flow cookie are set with `Secure`, `HttpOnly` and
> `SameSite=Lax`. HSTS (max-age 2 years, includeSubDomains) is sent on every response.

### 2.3.2 🔍 Cookie session tokens have HttpOnly
- **Applicable:** Yes
- **Upload:** **Nothing.** TAC Security's DAST scanner tests this row. Just paste the comment.
- **Developer comment:**
> Every cookie Wi sets (the session and the OAuth state, PKCE and flow cookies) is `HttpOnly`, so no
> script can read it. Nothing authentication-related is kept in browser storage.

### 2.3.3 Session tokens instead of static API secrets
- **Applicable:** Yes
- **Upload:** [CASA_code_evidence.pdf](https://github.com/aibuilder-ramana/Wi-MVP/raw/docs/casa-submission/docs/security/casa-evidence/pdf/CASA_code_evidence.pdf), section **"Session token"** (`issue_session_cookie` creates a new token at each sign-in).
- **Developer comment:**
> **Browsers:** each successful sign-in creates a new per-user session token:
> - a JWT (HS256) with the user id, issued-at and expiry;
> - signed with a 256-bit server secret;
> - set as an HttpOnly cookie.
>
> No static API key is given to any user or browser. Static secrets exist only between Wi's own
> backend services, over the encrypted private network, and are never exposed to clients.

### 2.3.4 🔍 Stateless tokens protected against tampering
- **Applicable:** Yes
- **Upload:** **Nothing.** TAC Security's DAST scanner tests this row. Just paste the comment.
- **Developer comment:**
> Session JWTs are HS256-signed with a 256-bit server secret (PyJWT):
> - **Algorithm pinned:** decoding allows HS256 only, so `none` and algorithm switching are refused.
> - **Checked on every request:** signature, `exp` and `iat`.
> - **Revocation:** a token issued before the user's last sign-out is refused.
> - **User reloaded:** the user row is reloaded each time, so a token for a deleted account is refused.

### 2.4.1 Re-authentication before sensitive changes
- **Applicable:** Yes
- **Upload:** [CASA_code_evidence.pdf](https://github.com/aibuilder-ramana/Wi-MVP/raw/docs/casa-submission/docs/security/casa-evidence/pdf/CASA_code_evidence.pdf), section **"Re-authentication before account deletion"**.
- **Developer comment:**
> - **Every account endpoint:** needs a full, valid session (signature, expiry and revocation checked
>   server-side).
> - **Deleting the account:** additionally needs secondary verification. The user asks for a new
>   one-time code, sent to the account's own WhatsApp number, and `DELETE /api/me` refuses (HTTP 401)
>   unless that code is valid, so a session alone can't delete the account.
> - **Connecting Google or Swiggy:** goes through the provider's own sign-in and consent.
> - **No other sensitive changes:** the sign-in phone number can't be changed.

## 3. Access control

### 3.1.1 / 3.1.2 / 3.1.3 Access control (one description for all three)
- **Applicable:** Yes (all three)
- **Upload:** [CASA_code_evidence.pdf](https://github.com/aibuilder-ramana/Wi-MVP/raw/docs/casa-submission/docs/security/casa-evidence/pdf/CASA_code_evidence.pdf), section **"Access control"**. Upload the same file on all three rows.
- **Developer comment** (paste the same text into 3.1.1, 3.1.2 and 3.1.3):
> **Authentication:**
> - **Users** sign in with a one-time code; a signed, revocable session cookie identifies them.
> - **Backend services** call each other with a service token in a header.
> - **Google and Meta webhooks** are verified by signature: Google OIDC for Pub/Sub, Meta's
>   `X-Hub-Signature-256`.
>
> **Roles:** two kinds of caller.
> 1. **Users:** can reach only their own data.
> 2. **Wi's own services:** reach internal endpoints with the service token.
>
> There is no end-user admin role. Operator actions (for example deleting an account on request) are
> internal endpoints that need the service token.
>
> **Enforcement, on the server only, in one place per surface:**
> - **Every `/api/*` endpoint** depends on `get_current_user`, which verifies the session server-side.
> - **Every internal endpoint** depends on a service-token check that compares in constant time and
>   fails closed when unconfigured.
> - **Every database query** for user data is scoped to the user id from the verified session, never
>   to an id the client sends.
>
> **Least privilege (3.1.1):**
> - Users get only their own data.
> - Services hold only the credentials they need.
> - Google access is read-only for Gmail and Calendar; sending mail needs the user's explicit
>   confirmation of each draft.
> - The monitoring console reads usage tables through a read-only database role.
>
> **Attributes can't be manipulated (3.1.2):**
> - The user id comes only from the signed session.
> - Request bodies are validated typed models (Pydantic) with no fields for user id, role or owner.
> - Unknown fields are ignored.
>
> **Fails securely (3.1.3):**
> - Any error in authentication (bad, expired or revoked token, deleted user, database error)
>   returns 401 or 403.
> - The service-token check refuses everything if the token is missing or misconfigured.
> - Unexpected exceptions return a generic 500 and never grant access.

### 3.1.4 IDOR protection
- **Applicable:** Yes
- **Upload:** [CASA_code_evidence.pdf](https://github.com/aibuilder-ramana/Wi-MVP/raw/docs/casa-submission/docs/security/casa-evidence/pdf/CASA_code_evidence.pdf), sections **"Access control"** and **"IDOR"** (`set_circle` and `person_detail` check ownership).
- **Developer comment:**
> **APIs where the user supplies identifiers or parameters (all require a session unless noted):**
> - `GET /api/circle/person/{person_id}`
> - `POST /api/circle/person/{person_id}/circle`
> - `POST /api/circle/person/{person_id}/topic/{topic_id}/dispute`
> - `GET /api/circle/topic/{topic_id}/best`
> - `GET /api/circle/people` and `GET /api/circle/search` (query filters)
> - `POST /api/circle/ask`
> - `GET` and `PATCH /api/me`, `POST /api/me/delete-code`, `DELETE /api/me`
> - `GET /api/me/invite`, `GET /api/usage`
> - `GET /api/workspace`, `PATCH /api/workspace/contact-channel`
> - `POST /api/connectors/{google,sms,linkedin}/{connect,disconnect}`
> - `GET /expert/{token}` and `/expert/{token}/answer`, `POST /expert/{token}/pay`: unauthenticated,
>   128-bit random capability tokens
> - `GET` and `POST /connect/whatsapp/{token}`, `/connect/swiggy/{token}`: signed, single-use tokens
> - `POST /auth/otp/request` and `/auth/otp/verify` (phone and code in the body)
> - `POST /api/waitlist`
>
> **Protection:**
> - The user id is never taken from the request; it comes from the verified session.
> - Every lookup by id also checks ownership (`record.user_id == session user`), and returns 404
>   otherwise, so ids from other users reveal nothing.
> - Lists and searches are always filtered by the session's user id.
> - "Me" endpoints act only on the session's own account.
> - Unauthenticated links use unguessable random or HMAC-signed tokens that expire.
> - There are no endpoints for listing or deleting other users' records.

### 3.1.5 🔍 Anti-CSRF
- **Applicable:** Yes
- **Upload:** **Nothing.** TAC Security's DAST scanner tests this row. Just paste the comment.
- **Developer comment:**
> Two layers:
> 1. **The cookie:** the session cookie is `SameSite=Lax`, so browsers don't send it on cross-site
>    POST, PATCH or DELETE requests.
> 2. **The server:** it refuses any state-changing request (POST, PATCH, PUT, DELETE) that a browser
>    marks as coming from another site (`Sec-Fetch-Site: cross-site` or `same-site`, with an `Origin`
>    check against the allowlist when that header is missing), with HTTP 403.
>
> **Also:**
> - **CORS:** an explicit allowlist, never `*` with credentials.
> - **API bodies:** JSON.
> - **OAuth:** uses a random `state` and PKCE.
> - **Unauthenticated endpoints:** protected by per-IP and per-phone rate limits.

### 3.1.6 🔍 Directory browsing disabled
- **Applicable:** Yes
- **Upload:** **Nothing.** TAC Security's DAST scanner tests this row. Just paste the comment.
- **Developer comment:**
> **No directory listing anywhere:** static files are served from a fixed folder without indexes, and
> `/static/` returns 404.
>
> **API documentation pages** (`/docs`, `/redoc`, `/openapi.json`) are turned off in production and
> return 404.

### 3.2.1 Only secure OAuth 2.0 flows
- **Applicable:** Yes
- **Upload:** [CASA_code_evidence.pdf](https://github.com/aibuilder-ramana/Wi-MVP/raw/docs/casa-submission/docs/security/casa-evidence/pdf/CASA_code_evidence.pdf), section **"OAuth"** (`get_authorization_url` creates the PKCE code verifier).
- **Developer comment:**
> Wi is an OAuth 2.0 client of Google (Gmail and Calendar read access) and Swiggy (food ordering).
>
> **Both use the Authorization Code flow with PKCE (S256):**
> - The code verifier is generated per authorization and kept in a short-lived HttpOnly cookie.
> - The code is exchanged server-side with the client secret.
>
> **Not used:** the Implicit flow and the Resource Owner Password Credentials flow. Tokens never reach
> the browser; refresh tokens are stored encrypted on the server.

### 3.2.2 OAuth redirect_uri and state validated
- **Applicable:** Yes
- **Upload:** [CASA_code_evidence.pdf](https://github.com/aibuilder-ramana/Wi-MVP/raw/docs/casa-submission/docs/security/casa-evidence/pdf/CASA_code_evidence.pdf), section **"OAuth"** (`generate_state`, and `google_callback` refuses a missing or mismatched state).
- **Developer comment:**
> **`redirect_uri`** is fixed in server configuration, the same value registered with Google and
> Swiggy, and never taken from the request, so it can't be used for an open redirect.
>
> **`state`:**
> - `secrets.token_urlsafe(32)` (256 bits) per authorization.
> - Stored in a 10-minute HttpOnly, Secure, SameSite=Lax cookie.
> - Compared on the callback; a missing or mismatched `state` is refused (HTTP 400) before any code
>   exchange.
>
> **After a successful connection,** Wi redirects only to fixed internal paths (`/workspace`,
> `/login`).

### 3.3.1 Admin interfaces use MFA
- **Applicable:** Yes
- **Upload:** Two screenshots:
  1. Open <https://grafana-production-f917db01.up.railway.app/login> in a private window and screenshot it: only **"Sign in with Google"**, no username/password form.
  2. Open <https://myaccount.google.com/signinoptions/twosv> (the admin's Google account) and screenshot **2-Step Verification: On**.
- **Developer comment:**
> **The only administrative interface exposed by the application is the monitoring console
> (Grafana):**
> - Sign-in is Google only, so the administrator's Google 2-Step Verification is enforced.
> - Password login is switched off entirely: form, API and basic authentication. Verified that the
>   correct admin password is refused.
> - New sign-ups are disabled.
>
> **Wi has no admin UI of its own.** Operator actions are internal API calls that need the service
> token.
>
> **Infrastructure consoles:** Railway, GitHub and Google Cloud all require MFA on the owner's account.

## 4. Communications

### 4.1.1 TLS for all connections, TLS 1.2+
- **Applicable:** Yes
- **Upload:** **SSL Labs PDF:** open <https://www.ssllabs.com/ssltest/analyze.html?d=beta.getwi.app>, wait for the result (grade **A+**), then print the page and save it as PDF (Cmd+P, Save as PDF). `docs/security/casa-evidence/CASA_4.1_ssllabs_summary.txt` is a text summary of the same result, if you want to add it.
- **Developer comment:**
> **Public endpoints:**
> - All are HTTPS only, behind Cloudflare (getwi.app, beta.getwi.app, demo.getwi.app) and Railway's
>   edge (webhook and service hosts).
> - **Protocols:** TLS 1.0 and 1.1 are refused; TLS 1.2 and 1.3 are accepted (verified on every public
>   host, 2026-11-23). No legacy-client exceptions.
> - **Ciphers:** modern suites only.
> - **HSTS:** max-age 2 years, includeSubDomains.
>
> **SSL Labs** for beta.getwi.app (2026-11-25): A+ on all four endpoints, TLS 1.2 and 1.3 only, no
> certificate issues (attached).
>
> **Internal traffic** between services and the database runs on Railway's private network, encrypted
> with WireGuard and not reachable from the internet.

### 4.1.2 Trusted TLS certificates
- **Applicable:** Yes
- **Upload:** The **same SSL Labs PDF** as 4.1.1.
- **Developer comment:**
> **Public endpoints** use certificates from publicly trusted CAs, issued and renewed automatically by
> Cloudflare and Railway. No self-signed or internal-CA certificates.
>
> **Outbound connections** (Google, Meta, OpenAI, Swiggy, the managed graph database) verify server
> certificates against the standard trust store, with verification on.
>
> **Service-to-service traffic** stays on Railway's encrypted private network.

### 4.1.3 No weak cryptography
- **Applicable:** Yes
- **Upload:** **Nothing required**: the developer comment is the written description the row asks for. Optional: [CASA_code_evidence.pdf](https://github.com/aibuilder-ramana/Wi-MVP/raw/docs/casa-submission/docs/security/casa-evidence/pdf/CASA_code_evidence.pdf), section **"Cryptographic failures"** (`TokenEncryption`).
- **Developer comment:**
> **Cryptographic operations Wi performs:**
>
> | Operation | Algorithm | Keys |
> |---|---|---|
> | **Encryption at rest of OAuth tokens** (Google and Swiggy refresh/access tokens) | Fernet: AES-128-CBC with HMAC-SHA256 (encrypt-then-MAC); `cryptography` library | **Key:** 256-bit (128-bit encryption + 128-bit MAC). **IV:** 128-bit, random per encryption from the OS CSPRNG. **Storage:** randomly generated key in Railway's encrypted secret variables, never in code. **Rotation:** MultiFernet, new key first, every token re-encrypted with a script; yearly or on suspicion (POLICIES.md §2; last rotated 2026-11-20) |
> | **Session tokens** | JWT HS256 (HMAC-SHA256) | 256-bit random secret in Railway's secret variables; rotated on suspicion (signs everyone out) |
> | **Sign-in codes, rate-limit keys and single-use link records** | HMAC-SHA256 | Separate 256-bit random secret, so the database holds no phone numbers, codes or tokens in a reversible form |
> | **One-time WhatsApp sign-in links** | HMAC-SHA256 signature over purpose, user and time window | Same secret, constant-time comparison |
> | **Service-to-service authentication** | 256-bit random token, constant-time comparison | Over the encrypted private network |
> | **Webhook verification** | Meta: HMAC-SHA256 (`X-Hub-Signature-256`). Google: OIDC JWT (RS256) verified with Google's public keys | Meta app secret stored as a secret variable |
> | **Hashing for de-duplication** (not security) | SHA-256 | n/a |
> | **Transport** | TLS 1.2/1.3 | |
>
> **Not used:** MD5, SHA-1, DES/3DES, RC4, ECB mode or custom cryptography. Only the vetted libraries
> `cryptography`, PyJWT, Python's `hmac`, `hashlib` and `secrets`.

### 4.1.4 Crypto modules fail securely
- **Applicable:** Yes
- **Upload:** [CASA_code_evidence.pdf](https://github.com/aibuilder-ramana/Wi-MVP/raw/docs/casa-submission/docs/security/casa-evidence/pdf/CASA_code_evidence.pdf), section **"Cryptographic failures"** (Fernet's single `InvalidToken`, generic handling in `refresh_access_token`).
- **Developer comment:**
> **Fernet authenticates before decrypting** (HMAC-SHA256 over the ciphertext and IV), so a tampered
> or wrong-key token fails as a single `InvalidToken`. No padding error is ever reached or revealed,
> so there's no padding oracle.
>
> **When decryption or verification fails:**
> - The operation stops.
> - The error is logged server-side without key material or plaintext.
> - The user gets a generic result: the connection is treated as needing reconnection.
>
> **Other checks** are constant-time and fail with one generic message:
> - **JWTs:** "Invalid or expired session".
> - **Sign-in codes:** "Incorrect or expired code".
> - **Link signatures and the service token:** generic messages too.
>
> **Misconfiguration:** a missing or placeholder key stops the service, rather than falling back to
> weak behaviour.

## 5. Data validation

**All 5.1.x rows are DAST (🔍).** Comments only; no upload.

### 5.1.1 🔍 HTTP parameter pollution
- **Applicable:** Yes
- **Upload:** **Nothing.** TAC Security's DAST scanner tests this row. Just paste the comment.
- **Developer comment:**
> Parameters are parsed by FastAPI and Pydantic into typed fields exactly once; duplicate parameters
> are not merged into logic, and unexpected fields are ignored. No parameters are reflected into
> client-side URLs.

### 5.1.2 🔍 Redirects limited to allowlisted URLs
- **Applicable:** Yes
- **Upload:** **Nothing.** TAC Security's DAST scanner tests this row. Just paste the comment.
- **Developer comment:**
> **Redirects go only to:**
> - fixed internal paths (`/workspace`, `/login`);
> - authorization URLs built on the server for Google and Swiggy.
>
> No endpoint accepts a user-supplied redirect target or `next` URL.

### 5.1.3 🔍 No eval / dynamic code execution
- **Applicable:** Yes
- **Upload:** **Nothing.** TAC Security's DAST scanner tests this row. Just paste the comment.
- **Developer comment:**
> No `eval`, `exec` or other dynamic code execution in application code, server or client, verified
> by search. User input is never executed. The browser CSP has no `unsafe-eval`.

### 5.1.4 🔍 Template injection
- **Applicable:** Yes
- **Upload:** **Nothing.** TAC Security's DAST scanner tests this row. Just paste the comment.
- **Developer comment:**
> **Server-rendered pages:** fixed templates; every dynamic value is escaped with `html.escape`. User
> input is never used as a template or compiled.
>
> **LLM prompts:** templates are static; user text is passed as data.

### 5.1.5 🔍 SSRF
- **Applicable:** Yes
- **Upload:** **Nothing.** TAC Security's DAST scanner tests this row. Just paste the comment.
- **Developer comment:**
> **The server calls only fixed provider endpoints:** Google, Meta, OpenAI, Swiggy, and the managed
> graph database. The base URLs for model calls are restricted by an allowlist (`LLM_ALLOWED_BASE_URLS`).
>
> **No endpoint fetches a URL supplied by the user.** The LinkedIn profile URL a user enters must be a
> `linkedin.com` or `lnkd.in` link, and is only passed as text to a search model, never fetched by our
> server.

### 5.1.6 🔍 XPath / XML injection
- **Applicable:** Yes
- **Upload:** **Nothing.** TAC Security's DAST scanner tests this row. Just paste the comment.
- **Developer comment:**
> Wi parses no XML and uses no XPath; all APIs accept and return JSON only.

### 5.1.7 🔍 XSS
- **Applicable:** Yes
- **Upload:** **Nothing.** TAC Security's DAST scanner tests this row. Just paste the comment.
- **Developer comment:**
> - **Server-rendered HTML:** every value is escaped with `html.escape`.
> - **Client-side rendering:** every user- or data-derived value goes through `escapeHtml` before
>   being inserted, including names and topics that come from email.
> - **Content-Security-Policy:**
>   - `script-src 'self'`: scripts only from Wi's own files, no inline scripts and no `unsafe-eval`;
>   - `object-src 'none'`, `base-uri 'self'`, `frame-ancestors 'none'`.
> - **Cookies:** HttpOnly.

### 5.1.8 🔍 Database injection
- **Applicable:** Yes
- **Upload:** **Nothing.** TAC Security's DAST scanner tests this row. Just paste the comment.
- **Developer comment:**
> **All queries use the SQLAlchemy ORM or bound parameters.**
>
> **The only SQL built as text** uses table names from fixed lists in code or from
> `information_schema`, never user input.
>
> **The graph database (Cypher):** queried with parameters.

### 5.1.9 🔍 OS command injection
- **Applicable:** Yes
- **Upload:** **Nothing.** TAC Security's DAST scanner tests this row. Just paste the comment.
- **Developer comment:**
> The application runs no shell commands and makes no subprocess calls, verified by search. User input
> never reaches an OS command.

### 5.1.10 🔍 LFI / RFI
- **Applicable:** Yes
- **Upload:** **Nothing.** TAC Security's DAST scanner tests this row. Just paste the comment.
- **Developer comment:**
> No file paths are built from user input. Static files come from one fixed directory through the
> framework's static handler, which rejects path traversal. No remote includes; templates are fixed
> files in the codebase.

### 5.2.1 Malicious file uploads
- **Applicable:** No
- **Upload:** **Nothing** (Applicable = No).
- **Developer comment:**
> Not applicable. Wi accepts no file uploads anywhere: no upload endpoints, no multipart file fields.
> Users interact by WhatsApp text and button taps, and through JSON forms on the website.

## 6. Configuration

### 6.1.1 No components with known exploitable vulnerabilities
- **Applicable:** Yes
- **Upload:** [CASA_6.1.1_dependency_scan.pdf](https://github.com/aibuilder-ramana/Wi-MVP/raw/docs/casa-submission/docs/security/casa-evidence/pdf/CASA_6.1.1_dependency_scan.pdf) (no known vulnerabilities in any of the 5 services).
- **Developer comment:**
> **Dependencies** are pinned in a lockfile per service: 469 pinned packages across 5 services.
>
> **Scan:** pip-audit (PyPA advisory database and OSV) on 2026-11-25 against `main` found no known
> vulnerabilities in any service, so none at CVSS 7.0 or higher. Output attached.
>
> **Container base images** are pinned to current versions. Dependency and secret scanning are also
> defined as CI workflows.

### 6.2.1 🔍 Debug modes disabled
- **Applicable:** Yes
- **Upload:** **Nothing.** TAC Security's DAST scanner tests this row. Just paste the comment.
- **Developer comment:**
> - **All services** run with `APP_ENV=production`.
> - **FastAPI and Uvicorn** run without debug or autoreload.
> - **Interactive API docs** (`/docs`, `/redoc`, `/openapi.json`) are off in production and return 404.
> - **Errors** return generic messages without stack traces.

### 6.3.1 🔍 Origin header not used for access control
- **Applicable:** Yes
- **Upload:** **Nothing.** TAC Security's DAST scanner tests this row. Just paste the comment.
- **Developer comment:**
> **Origin is never used to authenticate or authorise a request.** Authentication is the signed
> session cookie, the service token, or a Google or Meta signature.
>
> **Origin and Sec-Fetch-Site are only used to refuse requests:**
> - the CORS allowlist (never an arbitrary or reflected origin, never `*` with credentials);
> - refusing cross-site state-changing requests (CSRF).
>
> They can never grant access.

### 6.4.1 Not susceptible to subdomain takeover
- **Applicable:** Yes
- **Upload:** **DNS export:** Cloudflare dashboard, then **getwi.app**, then **DNS**, then **Records**, then **Import and Export**, then **Export** (downloads a zone file). Upload that file, or a screenshot of the full records list instead.
- **Developer comment:**
> **DNS** for getwi.app is managed in Cloudflare. Every record is explicitly defined and points to
> resources we control:
> - getwi.app (the website);
> - beta.getwi.app and demo.getwi.app (the app, hosted on Railway, custom domains verified there).
>
> **No wildcard records, and no records pointing to deleted or inactive third-party services.**
>
> **Railway hostnames** exist only for services that serve traffic; an unused one was removed on
> 2026-11-23.
>
> **Verified 2026-11-23:** every public hostname serves the expected service.

### 6.5.1 No credentials or payment details in logs
- **Applicable:** Yes
- **Upload:** [CASA_6.5.1_login_log_sample.pdf](https://github.com/aibuilder-ramana/Wi-MVP/raw/docs/casa-submission/docs/security/casa-evidence/pdf/CASA_6.5.1_login_log_sample.pdf) (production log of a real login). No payment log: Wi takes no payments.
- **Developer comment:**
> **What isn't there to log:** Wi has no passwords and processes no payment card data, so a payment
> log is not applicable.
>
> **Protections:**
> - **Sign-in codes** are never logged, and only an HMAC of each code is stored.
> - **Session tokens and cookies** are never logged; request logs record method, path and status only,
>   never headers, cookies or bodies.
> - **One-time tokens in URLs** (query strings and `/connect/…`, `/expert/…` paths) are redacted from
>   every log line and trace.
> - **PII:** every log line is masked (phone numbers to the last 4 digits, emails to the domain).
> - **A second layer** in the telemetry collector repeats the redaction.
>
> Attached: production log lines from a real sign-in. They contain no code, token, cookie or unmasked
> phone number.

### 6.6.1 Browser storage cleared on logout
- **Applicable:** Yes
- **Upload:** **Nothing required**: the developer comment is the written description the row asks for.
- **Developer comment:**
> **Nothing remains:** after logout, Wi leaves no confidential data or authentication material in the
> browser.
> - The app stores nothing in localStorage, sessionStorage or IndexedDB.
> - The only authentication material is the HttpOnly session cookie; logout deletes it and revokes it
>   on the server.
> - Short-lived OAuth flow cookies expire within 10 minutes.
>
> **No caching:** every page and API response sends `Cache-Control: no-store`, so no account data
> stays in the browser cache.

### 6.7.1 Server-side secrets stored securely
- **Applicable:** Yes
- **Upload:** [CASA_code_evidence.pdf](https://github.com/aibuilder-ramana/Wi-MVP/raw/docs/casa-submission/docs/security/casa-evidence/pdf/CASA_code_evidence.pdf), section **"Secrets"**. Optional: a screenshot of a Railway service's **Variables** tab with values hidden (Railway masks them by default), showing secrets are kept there. Make sure no value is visible.
- **Developer comment:**
> **Where secrets live:**
> - API keys, OAuth client secrets, the encryption key, session and HMAC keys, and the service token
>   are kept only in Railway's secret variables, encrypted at rest (AES-256), and injected as
>   environment variables at runtime.
> - Never in source code or images: a gitleaks scan of all 411 commits on 2026-11-25 found no
>   secrets.
> - Never printed or logged.
>
> **User tokens:** Google and Swiggy OAuth tokens are encrypted in the database with Fernet; the key
> is rotatable, and placeholder keys are refused in production.
>
> **Access policy (POLICIES.md §2):**
> - Only the owner's MFA-protected Railway account can read or change production secrets.
> - Secrets are generated randomly (256-bit) and set directly into Railway, never shared in chat or
>   files.
> - **Rotation:** yearly, or at once on suspicion.
>
> **Monitoring:**
> - Every change to production secrets or data access is recorded in `docs/security/ACCESS_LOG.md`
>   (for example the encryption key rotation on 2026-11-20).
> - Google Cloud service-account key changes are recorded by Cloud Audit Logs.
>
> **In transit:** service-to-service secrets travel only over Railway's encrypted private network.

---

## Before pressing submit

- [ ] Evidence uploaded: E1–E4 (ready), E5 SSL Labs PDF, E6 DNS export, E7 Grafana and Google MFA
      screenshots.
- [ ] "Applicable" set to **No** for 1.1.2, 1.1.3, 2.2.2 and 5.2.1; **Yes** for all others.
- [ ] The privacy policy states:
  - [ ] the Limited Use wording;
  - [ ] that chats with Wi are kept 30 days.
- [ ] Production is stable: no changes to login, sessions or public pages until the tester is done.
