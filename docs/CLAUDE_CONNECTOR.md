# Wi in Claude (the Claude connector)

Wi as a **custom connector** in Claude (web, desktop, mobile, Claude Code):
Claude does the talking and thinking; Wi provides its own abilities for the
signed-in user. Built on MCP (Model Context Protocol), served by
**wi-web-service** at **`https://beta.getwi.app/mcp`** - on its own paths of
the web app's host (Railway's plan allows only 2 custom domains per service).

Off until `MCP_ENABLED=true` (see "Turning it on").

## What Claude can do with Wi

| Tool | What it does | Runs |
|---|---|---|
| `about_me` | name, where they live, time zone, preferences, what they asked Wi to remember | read-only |
| `list_reminders` | their upcoming reminders, numbered | read-only |
| `set_reminder` | a new reminder (the user's own time words) - **arrives on WhatsApp** | wi_nudges, as on WhatsApp |
| `update_reminder` | move, snooze, done, skip, pause, resume, cancel, undo | wi_nudges (marked destructive: Claude asks first) |
| `find_wi_expert` | a Wi Expert for a question, with the link to chat or book | demo/expert.py (one gpt-4o call, $5/day budget) |

**Never through this door:** Gmail, Calendar or Contacts content, the
user's phone number or email, their connected Google account, their
WhatsApp chats with Wi. (Google approved Wi's Gmail access for Wi itself;
passing it to another company's AI is a separate question for Google.)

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
Claude ──HTTPS──► beta.getwi.app (wi-web-service; ConnectorPaths sends these paths → wi_web_service/mcp/)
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
| `wi_web_service/mcp/server.py` | MCP server (mcp 2.x `MCPServer`), the 5 tools, DNS-rebinding protection |
| `wi_web_service/mcp/provider.py` | OAuth: clients, codes, tokens; redirect allowlist; refresh rotation |
| `wi_web_service/mcp/tokens.py` | signed JWT tokens (HS256, `MCP_TOKEN_SECRET`), bound to issuer, audience, kind |
| `wi_web_service/mcp/consent.py` | sign-in and Allow pages; the Allow form is bound to request + user |
| `wi_super_root/claude_connector.py` | the abilities: about_me, reminders, find_expert |
| `wi_super_root/internal_api.py` | `/internal/claude/about-me`, `/reminders`, `/find-expert` |

**Storage: no new tables.** Redis (wi-web-service's) holds registered
clients (a year from last use), pending Allow requests (10 min), codes
(5 min, single use) and used refresh tokens (rotation). Tokens themselves
are signed, not stored.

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

- Goals (create, log progress, show progress): needs tables - a later
  migration, then three more tools.
- Gmail / Calendar tools: only after checking Google's Limited Use rules.
- Listing the connector in Claude's directory.
