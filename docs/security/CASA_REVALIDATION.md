# CASA revalidation: the 4 rows TAC failed

For each row in the TAC portal:
1. Keep **Applicable = Yes**.
2. Click the copy button on the answer box and paste it over the old answer.
3. Delete the old images and upload the ones listed (click a name to download it).

Then submit for revalidation. Every other row stays as it is.

The answers avoid code-like strings (HTML tags, script URLs) so the portal's firewall accepts them.

## Row 9 · 2.1.1 · No passwords or session tokens in URL parameters

**Answer** (1349 of 1500 characters):

```text
Changed: the WhatsApp one-time link no longer has the token in the URL path or query.
1. Link: https://beta.getwi.app/connect/whatsapp#TOKEN (Swiggy: /connect/swiggy#TOKEN). The token is in the URL fragment, which browsers never send to a server. So it is never in a request line, server/proxy log or Referer.
2. GET /connect/whatsapp has no token. The page script copies the fragment into a hidden form field. history.replaceState removes it from the address bar and history entry, so bookmarks and history don't keep it. Continue POSTs it in the body.
3. The POST checks the HMAC-signed token (≤30 min), uses it once, and sets the session as an HttpOnly, Secure, SameSite cookie. Old path routes are removed (404).
4. APIs refuse credentials in the URL: every service answers 400 to ?token=, ?access_token=, ?api_key=, ?password=, ?session= and similar names, before any route runs.
5. Secrets travel only in headers, cookies or bodies: login code and phone in POST bodies, session in the HttpOnly cookie, service token in the X-Service-Token header. There are no passwords.
6. Every page and API response sends Cache-Control: no-store and Referrer-Policy: strict-origin-when-cross-origin. Query strings are stripped from every logged URL.
Evidence: live tests (old path 404, no token on GET, credential query 400, code in POST body), code, tests.
```

**Images** (4):

- [2.1.1_live_no_token_in_url.png](https://github.com/aibuilder-ramana/Wi-MVP/raw/main/docs/security/casa-evidence/images/2.1.1_live_no_token_in_url.png)
- [2.1.1_code.png](https://github.com/aibuilder-ramana/Wi-MVP/raw/main/docs/security/casa-evidence/images/2.1.1_code.png)
- [2.1.1_guard_and_tests.png](https://github.com/aibuilder-ramana/Wi-MVP/raw/main/docs/security/casa-evidence/images/2.1.1_guard_and_tests.png)
- [live_no_secrets_in_url.png](https://github.com/aibuilder-ramana/Wi-MVP/raw/main/docs/security/casa-evidence/images/live_no_secrets_in_url.png)

## Row 31 · 5.1.1 · Protect against HTTP parameter pollution

**Answer** (1259 of 1500 characters):

```text
1. Duplicates refused: every service (wi-web-service, wi-super-root, wi-ingestion, llm-gateway) installs one middleware.
   - It parses the query string with the framework's own parser (parse_qsl, "&", after percent-decoding).
   - A repeated name gets 400 before any route or dependency runs, e.g. ?a=1&a=2, ?a=1&%61=2, ?a=&a=x.
   - So parsing is consistent: no endpoint picks between conflicting values, and proxy, framework and handler can't disagree. Refusals are logged with names only.
2. Every parameter is validated server-side for type, length or range, and allowed values (FastAPI/Pydantic, 422 otherwise):
   - sources: ^[a-z]+(,[a-z]+)*$ and only gmail/calendar;
   - sort: tie, recent or expertise; filter: dormant, active or onwi;
   - limit 1-100, offset ≥0; q ≤100 characters; OAuth code ≤2048, state ≤256.
   - Request bodies are typed Pydantic models.
3. Parameters can't change security decisions:
   - the user comes from the signed session cookie, services from X-Service-Token, webhooks from Meta HMAC / Google OIDC signatures;
   - OAuth state is compared with an HttpOnly cookie;
   - credentials in the query are refused.
Evidence: live test on all 4 production services (single value 200, repeat 400, out-of-range 422), code, tests.
```

**Images** (2):

- [5.1.1_live_duplicate_params_refused.png](https://github.com/aibuilder-ramana/Wi-MVP/raw/main/docs/security/casa-evidence/images/5.1.1_live_duplicate_params_refused.png)
- [5.1.1_code_and_tests.png](https://github.com/aibuilder-ramana/Wi-MVP/raw/main/docs/security/casa-evidence/images/5.1.1_code_and_tests.png)

## Row 37 · 5.1.7 · Context-aware output escaping (XSS)

**Answer** (1485 of 1500 characters):

```text
Encoding per output context plus CSP:
1. HTML text and attributes (title, data-label, value): the escapeHtml helper (pages/common.js) turns the five HTML special characters (ampersand, less-than, greater-than, double and single quote) into entities. Server pages use Python html.escape with quote=True. Examples: contact names from email headers, topic labels, the user's question.
2. JS context: the jsArg helper encodes a string argument of an inline handler (e.g. a person id in openPerson) as a JSON string literal, then HTML-escapes it. User data is never written into a script block; it arrives as JSON from our API and is set with textContent or value. No dynamic code evaluation is used anywhere.
3. URLs: the safeUrl helper allows href and src only for https or a same-site path, then escapes. Other schemes (scripting, data, plain http, protocol-relative) become empty. Query values use encodeURIComponent and urllib.parse.quote. Examples: Google profile picture, LinkedIn URL, search term, WhatsApp chat link.
4. HTML is built only from these encoded values; a test fails any page script that puts a raw value in a handler, href or src. No user HTML is accepted or rendered.
5. CSP: script-src self plus a per-response nonce, no unsafe-inline or unsafe-eval, object-src none, frame-ancestors none. Inline handlers run through a shim that only calls named functions with literal arguments.
Evidence: helpers and their use, tests with a hostile name per context, browser test.
```

**Images** (3):

- [5.1.7_encoding_per_context.png](https://github.com/aibuilder-ramana/Wi-MVP/raw/main/docs/security/casa-evidence/images/5.1.7_encoding_per_context.png)
- [5.1.7_tests.png](https://github.com/aibuilder-ramana/Wi-MVP/raw/main/docs/security/casa-evidence/images/5.1.7_tests.png)
- [live_xss_template_injection.png](https://github.com/aibuilder-ramana/Wi-MVP/raw/main/docs/security/casa-evidence/images/live_xss_template_injection.png)

## Row 48 · 6.7.1 · Server-side secrets stored securely

**Answer** (1464 of 1500 characters):

```text
1. Storage: every production secret is a sealed Railway variable. It is encrypted at rest and given to the service at start, but no person can view it in the dashboard, CLI or API; it can only be replaced. A secret several services use is one sealed shared variable that each allowed service references. None are in code, git (gitleaks: no findings) or images.
2. Least privilege: docs/security/SECRETS.md maps each secret to the only services allowed to hold it. llm_gateway/secret_policy.py enforces this, and a test keeps the two equal.
   - Examples: SESSION_SECRET_KEY only wi-web-service; META_WHATSAPP_APP_SECRET only wi-super-root. Unused secrets were deleted.
3. Retrieval logging and alerts: at every start, each service logs one "secret loaded" line per secret it received (service, deployment, name; never the value) to Loki/Grafana.
   - A secret outside the policy is logged as an error and pages via the Grafana alert "A service holds a secret it shouldn't".
   - Use is monitored: refused tokens and webhook signatures are logged, OpenAI use is metered with budget alerts, and failed OAuth refreshes alert.
   - Changes by people are recorded in ACCESS_LOG.md.
4. Rotation and revocation, per secret (SECRETS.md): yearly, and at once if exposed. ENCRYPTION_KEY rotates with no downtime (MultiFernet + re-encryption; last 2026-11-20); vendor keys are replaced and the old one revoked.
Evidence: sealed check, policy, startup log, alert, code, tests.
```

**Images** (4):

- [6.7.1_sealed_check.png](https://github.com/aibuilder-ramana/Wi-MVP/raw/main/docs/security/casa-evidence/images/6.7.1_sealed_check.png)
- [6.7.1_access_policy_and_rotation.png](https://github.com/aibuilder-ramana/Wi-MVP/raw/main/docs/security/casa-evidence/images/6.7.1_access_policy_and_rotation.png)
- [6.7.1_live_startup_record.png](https://github.com/aibuilder-ramana/Wi-MVP/raw/main/docs/security/casa-evidence/images/6.7.1_live_startup_record.png)
- [6.7.1_enforcement_code_alert_tests.png](https://github.com/aibuilder-ramana/Wi-MVP/raw/main/docs/security/casa-evidence/images/6.7.1_enforcement_code_alert_tests.png)
