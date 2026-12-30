# Wi in Claude (the Claude connector)

Wi as a **custom connector** in Claude (web, desktop, mobile, Claude Code):
Claude does the talking and thinking; Wi provides its own abilities for the
signed-in user. Built on MCP (Model Context Protocol), served by
**wi-web-service** at **`https://beta.getwi.app/mcp`** - on its own paths of
the web app's host (Railway's plan allows only 2 custom domains per service).

Off until `MCP_ENABLED=true` (see "Turning it on").

## What Claude can do with Wi

**Wi Experts only** (owner's choice, 2026-12-04):

| Tool | What it does | Runs |
|---|---|---|
| `find_wi_expert` | a Wi Expert for the user's question (their city shapes it), with the link to chat with them or book a call on Wi | demo/expert.py (one gpt-4o call, $5/day budget) |

Booking and payment happen only on Wi's page. Nothing else goes through this
door: not reminders, not what Wi remembers, not Gmail, Calendar or Contacts,
not the user's phone, email or WhatsApp chats.

## How a user connects

1. Claude → **Settings → Connectors → Add custom connector** → `https://beta.getwi.app/mcp`.
2. Claude opens **beta.getwi.app/consent**: sign in with the usual 6-digit
   code on WhatsApp (existing Wi accounts only - no sign-up here), see what
   Claude can and can't do, **Allow** or **Not now**.
3. Claude gets tokens for that one account and lists Wi's tools.

Disconnect: remove the connector in Claude, or **sign out everywhere** on
Wi (that ends every Claude token within the hour - access tokens are
checked against `users.sessions_revoked_at` on every call).

## How it works

```
Claude ──HTTPS──► beta.getwi.app (wi-web-service; ConnectorPaths sends these paths → wi_web_service/connectors/claude_mcp/)
                    /.well-known/oauth-authorization-server   discovery (MCP SDK)
                    /.well-known/oauth-protected-resource/mcp
                    /register   dynamic client registration (only allowed redirect URIs)
                    /authorize  → /consent (sign in + Allow)  → back to Claude with a code
                    /token      code + PKCE verifier → access + refresh tokens
                    /mcp        the tools (Bearer token)
                        └─► wi-super-root /internal/claude/* (service token) → claude_connector.py
```

| File | Role |
|---|---|
| `wi_web_service/connectors/claude_mcp/server.py` | MCP server (mcp 2.x `MCPServer`), the one tool, `ConnectorPaths`, DNS-rebinding protection |
| `wi_web_service/connectors/claude_mcp/provider.py` | OAuth: clients, codes, tokens; redirect allowlist; refresh rotation |
| `wi_web_service/connectors/claude_mcp/tokens.py` | signed JWT tokens (HS256, `MCP_TOKEN_SECRET`), bound to issuer, audience, kind |
| `wi_web_service/connectors/claude_mcp/consent.py` | sign-in and Allow pages; the Allow form is bound to request + user |
| `wi_super_root/claude_connector.py` | find_expert |
| `wi_super_root/internal_api.py` | `/internal/claude/find-expert` |

**Storage: no Redis, no new tables** (production has no Redis). A
registered client's details are encrypted into its client id; the pending
Allow request (10 min) and the authorization code (5 min) are signed tokens;
"works once" for requests, codes and refresh tokens is a row in Postgres'
existing `auth_used_tokens` (hashed keys, expiring). Access and refresh
tokens are signed, not stored.

**Security notes**
- The MCP SDK enforces the protocol: PKCE S256, redirect URI matching between
  /authorize and /token, registration validation.
- Registration only for `MCP_ALLOWED_REDIRECT_URIS` (Claude's callbacks)
  and loopback (`http://localhost`, `127.0.0.1` - desktop clients, RFC 8252).
- Codes have 256 bits, work once; refresh tokens work once (reuse is logged
  and refused); access tokens last `MCP_ACCESS_TOKEN_MINUTES` (60).
- Who the user is comes only from the token, never from tool arguments.
- The Allow form carries an HMAC of request + user, so another site can't
  submit it; the site's cross-site refusal and per-IP limit also apply.
- Logs carry tool names and user ids, never the user's words.

## Turning it on (production)

1. **Secret** on wi-web-service: `MCP_TOKEN_SECRET` = 32+ random characters
   (only wi-web-service reads it - llm_gateway/secret_policy.py). Set 2026-12-04.
2. **Flag**: `MCP_ENABLED=true` on wi-web-service (`MCP_PUBLIC_URL` defaults
   to `https://beta.getwi.app`; the connector answers only its own paths there).
3. **Privacy policy**: add that, if the user connects Wi to Claude, the
   information the tools return goes to Anthropic.
4. Deploy wi-web-service; check
   `https://beta.getwi.app/.well-known/oauth-authorization-server`, then
   connect from a Claude account.

(A separate `mcp.getwi.app` would need a third custom domain on
wi-web-service - not on the current Railway plan. To move later: add the
domain, set `MCP_PUBLIC_URL=https://mcp.getwi.app`; connected users connect again.)

## Not yet

- Listing the connector in Claude's directory.

## ChatGPT app (`/chatgpt/mcp`)

- **Sign in when the app is added** (owner, 2026-12-30; it was "sign in only when
  needed" from 2026-12-29). Every request without a token gets a 401 that points at
  `/.well-known/oauth-protected-resource/chatgpt/mcp`, so ChatGPT shows Wi's sign-in
  and the Allow page as soon as the app is connected. Every tool is `SIGNED_IN_ONLY`.
- **The number every time** (owner, 2026-12-30). Connecting asks for the WhatsApp number
  and its code even when the browser is already signed in to Wi, so whatever the
  assistant publishes goes to the person who proved that number. The code check leaves
  a 10-minute proof cookie bound to that request and user (`consent.PROOF_COOKIE`).
- **Build my Wi profile** (owner, 2026-12-30). The Wi card (`wi_menu`) has a button
  that sends `widgets.PROFILE_PROMPT` as the user's message. The assistant calls
  `get_my_wi_profile`, writes a detailed summary and short facts (work, background,
  goals, health/money/travel only as shared, people by first name, everyday life, how
  they like to be helped), shows it, and calls `publish_my_wi_profile` only after a yes.
  Wi then removes sensitive details and files each fact (`user_profile_imports.py`).

### Hand-run eval cases (run by hand only; never as part of a PR)

| # | Do | Expect |
|---|----|--------|
| 1 | Add the Wi app in ChatGPT (developer mode, `https://askwi.ai/mcp`) | Wi's sign-in, then the Allow page, before any tool runs |
| 1b | Same, in a browser already signed in to Wi | Still asks for the number and WhatsApp code before Allow |
| 2 | "@Wi" then tap **Build my Wi profile** | The prompt appears as your message; a detailed draft (summary + facts) is shown; nothing is published yet |
| 3 | Reply "yes" to the draft | `publish_my_wi_profile` runs once; the reply says what was saved and what wasn't |
| 4 | Reply "no, drop the health part" instead | A revised draft without health; still not published |
| 5 | "Publish my profile to Wi" (no button) | The same flow: get profile, detailed draft, ask, publish only after yes |

## Both domains (owner, 2026-12-30)

The connector answers on `https://beta.getwi.app` and `https://askwi.ai`: the same tools and
the same Wi accounts, one server instance per domain (`claude_mcp/site.py`), because an
OAuth issuer is fixed per server and ChatGPT/Claude check it matches the address they used.
Tokens, the consent page and card links use the domain the request came in on; a token from
one domain doesn't work on the other (connect again there).

**One link for every app (owner, 2026-12-30): `https://askwi.ai/mcp`.** Claude and ChatGPT
both connect to it: it asks for sign-in the same way (401 pointing at
`/.well-known/oauth-protected-resource/mcp`), and which app is calling comes from the name it
registers with, not the address. `/chatgpt/mcp` stays only so earlier ChatGPT installs keep
working; don't hand it out.

**Gemini** (owner, 2026-12-30) uses the same link. Add it at gemini.google.com → Settings →
Connected apps / Connectors → **+ Custom**, URL `https://askwi.ai/mcp`, then sign in with the
WhatsApp number. Google's own limits apply: web app only to add it, personal Google account,
18+, History on; Google says US and English for now. Its per-person callback
`https://oauth-redirect.googleusercontent.com/r/user_bound_custom-mcp-<id>-<server>` is allowed
(`provider.GEMINI_CALLBACK`, only that prefix, not every Google relay); a client registering
with it is named "Gemini" so the pages say Gemini. Gemini shows tool results as text (no Wi
cards).

| # | Do | Expect |
|---|----|--------|
| G1 | Add `https://askwi.ai/mcp` as a custom app in Gemini (web) | "Sign in to Wi", then "Connect Wi to Gemini", then "Wi is connected to Gemini" and back |
| G2 | In Gemini: "find me an expert for my visa question" | Gemini calls Find a Wi Expert and names a real expert with their page link |

| | beta.getwi.app | askwi.ai (hand this out) |
|---|---|---|
| Every app | `https://beta.getwi.app/mcp` | `https://askwi.ai/mcp` |
| Earlier ChatGPT installs only | `https://beta.getwi.app/chatgpt/mcp` | `https://askwi.ai/chatgpt/mcp` |
