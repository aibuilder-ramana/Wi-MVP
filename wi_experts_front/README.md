# Wi Experts front

The expert onboarding, the expert's own area and the chats app (users talking to an expert's AI
twin and to the expert in person), built with Next.js as a **static export**
and served by `wi_web_service` under `/experts` (same origin as `/api` and `/auth`, so the
`wi_session` cookie works with no CORS). Node is only used to build it; production runs no
Node server.

- **Develop:** start the backend on :8003 with the `EXPERT_*` flags on in `.env.local`
  (`EXPERT_ONBOARDING_ENABLED=true`, `EXPERT_MARKETS=IN,US`, `EXPERT_GOOGLE_MODE=mock`,
  `EXPERT_IDENTITY_MODE=mock`,
  `EXPERT_ONBOARDING_RETURN_URL=http://localhost:3000/experts/onboarding/google`), then
  `npm run dev` here and open `http://localhost:3000/experts`. In development `next.config.ts`
  sends `/api/*` and `/auth/*` to `WI_BACKEND_URL` (default `http://127.0.0.1:8003`).
  Log in with a test number only, never a real user's.
- **The Wi web app** (`/experts/wi`: chat, connectors, channels, settings): the user's chat with
  Wi, the same conversation as their WhatsApp. `/api/chat/*` (wi_web_service/api/chat.py) passes
  each message to wi-super-root's `/internal/web/*`, which runs the same agent under the same
  per-number turn lock and returns the reply instead of sending it on WhatsApp
  (`turns.answer_on_web`). Signing in is the main site's `/login`. Locally a real message runs
  the real agent (and the model, with the key in `.env`): to look at the screens, point
  `WI_BACKEND_URL` at a stand-in that returns fixed data instead.
- **Develop the chats** (needs `REDIS_URL`, so run `make infra` first): in `.env.local` set
  `EXPERT_CHATS_ENABLED=true`, `EXPERT_TWIN_MODE=mock` (canned twin replies, no LLM call; `live`
  asks the model of `EXPERT_TWIN_MODEL`, empty = `EXPERT_LLM_MODEL`, and needs the OpenAI key) and
  `PUBLIC_BASE_URL=http://localhost:3000` (so the short chat links `/c/{token}` go through the
  Next dev server). Start uvicorn with `--timeout-graceful-shutdown 3`: an open event stream never
  ends by itself, and without it every `--reload` hangs while a tab is open. Seed a fictional
  expert with `python scripts/dev_seed_expert_chat.py` (local database only), open a chat with
  `POST /internal/expert-chats/open` (service token; it returns the short `url`) and open that
  url in the browser. To see both sides at once use two browsers (or `localhost` and
  `127.0.0.1`: cookies are separate) and get the expert's link from
  `POST /internal/expert-chats/{chat_id}/link` with `{"for": "expert"}`. Flag off, every chat
  route is a 404 and the chats screens say "Chats aren't available yet."
- **Check:** `npm run lint`, `npx tsc --noEmit`, `npm run build` (CI job `front` runs all three;
  the deploy waits for it).
- **Build:** `npm run build` writes `out/`. The `wi_web_service` Dockerfile builds it in a Node
  stage and copies it to `/srv/experts_front`. To serve a local build from uvicorn:
  `EXPERT_FRONT_ENABLED=true EXPERT_FRONT_DIR=$PWD/out`.
- **Serving:** `wi_web_service/expert_front.py` (flag `EXPERT_FRONT_ENABLED`, off by default).
  HTML gets `microphone=(self)` (voice answers) and `no-store`; `_next/static` is immutable.
  The global CSP middleware adds nonces, so no inline event handlers and no `eval`.

## Code map

Routes (all under `/experts`; the chat id travels in the query string because the export is static):

| Route | What |
|---|---|
| `/chats` | The chat list (selection by long-press or right-click, pin, twin on/off). |
| `/chat?c={id}` | One chat. `c=wi` is the Wi agent row (a placeholder for now). |
| `/expert?c={id}` | The expert's public profile as the user sees it. |
| `/twin`, `/settings` | The expert's Twin switch and Settings placeholder. |
| `/me` | Profile: the expert's own area (as before), or a placeholder for a plain user. |
| `/login` | Log in with a code sent on WhatsApp, then back to `?next=` (internal paths only, `safeNext`). |
| `/ui`, `/dev/chats` | **Development only** (`page.dev.tsx`, not in the export): the design-system showcase and a debug view of the chats store. |

Chats code:

- `src/lib/chats/`: `store.ts` is the only state of the chats area (module + `useSyncExternalStore`):
  the list, the threads (server messages unique by `id`, ordered by `seq`, plus an `outbox` of
  what I sent and the server hasn't confirmed), ticks, typing and the connection. Screens read
  only from it (`useChatList`, `useChatThread`, ...) and call its actions. `use-events.ts` is
  the tab's one `EventSource` to `/api/chats/events` (reconnects, resyncs what it missed, stops on
  429). `ticks.ts` repeats the ticks rule of `wi_web_service/expert_chats/rules.py`: keep them
  equal. `session.ts` is who is signed in (`GET /api/chats/me`), `next.ts` validates `?next=`.
  `types.ts` mirrors `wi_web_service/expert_chats/schemas.py`.
- `src/lib/api/chats.ts`: one function per `/api/chats` endpoint.
- `src/components/app/`: the screens' pieces: `AppShell` (session rules, header, footer, the
  stream) with `AppTabBar` (footer by role), `UserChat`, `ExpertChat`, `ChatView`,
  `ChatMessages`, `ConsultationsSheet`, `LiveConnection`.
- Design-system components added for the chats (each in `design-system/components/` and
  `src/components/ui/`): `ChatHeader`, `ChatListHeader`, `ChatListItem`, `ChatListSkeleton`,
  `SelectionBar`, `Ticks`, `TypingIndicator`, `SystemMessage`, `Composer`, `Switch`, `Menu`,
  `Sheet`, `TabBar`, `InfoCard`, `ConnectionBanner`, `ChatScreen`, `MessageList`,
  `NewMessagesButton`, `ChatMarkdown`, `SlotOptions`, `ConsultationRow`, `ProfileHeader`;
  `ChatBubble`, `Avatar`, `ScreenHeader` and the icons gained variants and props.

- `src/app/onboarding/<step>/`: one folder per step; order in `src/lib/onboarding/steps.ts`.
  `src/app/me/`: the expert's area (`/experts/me`, `/experts/me/verify`).
  `src/app/legal/`: placeholder legal texts; their versions must match
  `wi_web_service/expert_onboarding/rules.py` (`src/lib/legal/versions.ts`).
- `src/lib/api/`: `client.ts` (`apiFetch`, `ApiError`: the three error shapes, 401 -> phone),
  `types.ts` (the API's JSON), `expert.ts` (one function per endpoint).
- `src/lib/expert/`: the expert as the server returns it (`store.ts`), and where each
  `next_action` lives (`routing.ts`, `use-guard.ts`). There is no local draft: the server is the
  source of truth, so a reload never loses the place.
- API calls go to the domain root (`/api/...`, `/auth/...`), never under the base path; links
  and router pushes inside the app use the base path (Next adds it).

## Design system: single source of truth

- `design-system/` is the Wi Design System. Any new pattern, token or component a screen needs
  goes there in the same change (tokens.json + tokens.css + the component README + manifest.json),
  and its React version into `src/components/ui/`. Don't hand-edit `design-system/api/`.
- `design-system/tokens.css` is the only place token values live; Tailwind color names equal the
  token names. No arbitrary values (`text-[15px]`) for things a token covers.
- Icons are Lucide, imported from `@/components/ui` (never from `lucide-react` directly).
- Build screens with `Screen` + `ScreenHeader` + `src/components/ui`. One h1, one primary button
  in the footer, at most one callout per screen.

Before writing code, read the guide for the Next.js version in use in
`node_modules/next/dist/docs/`: this Next has breaking changes from older versions.
