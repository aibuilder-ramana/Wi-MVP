# Wi Experts front

The expert onboarding and the expert's own area, built with Next.js as a **static export**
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
- **Check:** `npm run lint`, `npx tsc --noEmit`, `npm run build` (CI job `front` runs all three;
  the deploy waits for it).
- **Build:** `npm run build` writes `out/`. The `wi_web_service` Dockerfile builds it in a Node
  stage and copies it to `/srv/experts_front`. To serve a local build from uvicorn:
  `EXPERT_FRONT_ENABLED=true EXPERT_FRONT_DIR=$PWD/out`.
- **Serving:** `wi_web_service/expert_front.py` (flag `EXPERT_FRONT_ENABLED`, off by default).
  HTML gets `microphone=(self)` (voice answers) and `no-store`; `_next/static` is immutable.
  The global CSP middleware adds nonces, so no inline event handlers and no `eval`.

## Code map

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
