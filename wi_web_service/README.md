# wi_web_service

The website (beta.getwi.app): the two web apps, sign-in, the JSON the apps call,
and the gate in front of wi-expert. One folder per job.

| Folder | What lives there |
|---|---|
| `main.py` | Builds the app: middleware, rate limit, error log, and the routers in order. No routes of its own except `/health`. |
| `config/` | Settings (environment variables). |
| `security/` | `csp.py`: the strict Content-Security-Policy on every HTML page. |
| `auth/` | Who you are: WhatsApp code sign-in (`routes.py`, `otp.py`), phone sign-in, guests (free messages), sessions, Google sign-in, account merge, rate limits. |
| `api/` | The JSON the user app calls: the chat with Wi, settings, connectors, WhatsApp number and verification, usage, account deletion. |
| `circle/` | Circle search (people from your Gmail and Calendar). |
| `connectors/` | Connecting outside services: `google_routes.py` (Gmail/Calendar consent and callback), `swiggy_routes.py`, `claude_mcp/` (the Claude connector). |
| `experts/` | Everything expert: `gate/` (every expert route forwarded to wi-expert, `/c/` short links, the demo inbox), `signin.py` (expert Google sign-in), `whatsapp_pages.py` + `whatsapp_twin.py` (the `/expert/{token}` pages WhatsApp cards open). |
| `fronts/` | Serving the two static web apps: `user_app.py` (site root), `expert_app.py` (`/experts`), `expert_share.py` (link previews for an expert's public page). |
| `legacy/` | The old server-rendered pages (`app_ui.py`, `ui.py`, `pages/`, `routes.py`): fallbacks when a web app build is missing, and `/invite`, `/usage`, the connect pages. Retired one at a time. |
| `user_front/` | The user app (Next.js): chat with Wi, experts, connectors, settings, Become an expert. |
| `experts_front/` | The expert app (Next.js) under `/experts`: chats, twin, calendar, profile, prices, public pages. |
| `static/` | Fonts, logos, expert images. |

## Addresses

**User app** (site root): `/`, `/expert-chat?chat=<id>`, `/expert-signup`, `/connectors`, `/channels`, `/settings`, `/circle`.

**Expert app** (`/experts`): `/chats`, `/chats/<id>`, `/twin` (+ `/knows`, `/rules`, `/source`), `/calendar` (+ `/availability`, `/google`, `/past`), `/consultation?id=`, `/me`, `/me/verify`, `/prices`, `/profile/edit`, `/settings`, `/p/<expert id>` (public page), `/legal/*`, `/demo-inbox`.

Old addresses move in one server redirect (`fronts/expert_app.py`); nothing redirects twice.
