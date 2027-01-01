# Wi Design System

> **ui-lab (2026-12-30): brand foundations.** Colours, type (Manrope), radii and logo now come from Wi's brand handoff; `tokens.css` is the truth. Token names are the old ones (`brand-blue` is petrol, `brand-green` is coral: decorative only, never text). State colours are error `#A23B32`, success `#3D6B47`, warning `#855A12`. Surfaces are 8px for users and 6px inside `data-side="expert"`; buttons are 8px on both. Icons: Lucide, 1.75px. The sections below that name blue, Inter or Space Grotesk describe the previous look.

Wi connects people with verified experts and their AI digital twins. This system is the look, voice and building blocks of the Wi Experts experience: a calm, light, blue-and-white mobile web app where every screen asks for one thing at a time.

Built from the Wi Experts Experience design canvas (expert onboarding v1–v3 and the customer WhatsApp flow). Values here are the exact ones used in those screens.

## How to change the UI (both apps)

Every visual change is made here, so it is reused everywhere.

- **Values** (color, size, radius, shadow, type): `tokens.css`. Type roles are defined only there.
- **Controls and shared pieces**: `components.css` (`.wi-btn`, `.wi-field`, `.wi-composer`, `.wi-send`, `.wi-avatar`, `.wi-name`, `.wi-nav-item`, `.wi-msg-own`, `.wi-offer`, `.wi-card`, `.wi-bubble`, `.wi-turn`, `.wi-turns`), imported by both apps. The React components use the same classes.
- **Screens** add layout only (width, margin, flex, responsive visibility). No hand-written colors, sizes, radii or font sizes.
- Missing something? Add a token or a variant here first, then use it.
- `check.mjs` enforces this in `npm run lint` of both apps (so in CI): it fails on hand-written
  sizes, colors and radii. An exception needs `ds-allow: reason` next to it.

## Principles

- **One thing per screen.** Each screen has one title, one job and one main button. If a screen needs explaining, split it.
- **Wi does the typing.** Prefill everything we can (browser autofill, Google name and photo, LinkedIn match, sample URLs on focus) and let people correct it.
- **Clear about AI and privacy.** Anything AI-made is labelled (the AI tag, "Verified by Wi" only after a real check). Say what we read and what stays private, in one short line.
- **Friendly, not loud.** Soft blue page, white cards, rounded corners, a little motion when something finishes. No gradients washes, no emoji in UI chrome.

## Voice and content

- Short, warm and plain. Second person: "Please add your email", "Where should we send your earnings?"
- Sentence case for titles and buttons ("Continue with Google", "Publish my profile"). The header label is the exception: **Building Your Wi**.
- Buttons say what happens: "Verify and continue", "Link my bank", "Yes, call me". Avoid "Submit" and "OK".
- Optional steps say so with an **Optional** tag and always offer a way out ("Skip LinkedIn for now", "Not now").
- Money: currency symbol, no decimals for whole amounts ("$75 per 30-min consultation").
- Emoji only inside chat messages, never in buttons, labels or headers.
- Don't use step counters like "02 / 10": the thin progress bar is enough.

## Visual foundations

**Color.** `surface-page` behind everything, `surface-card` for cards, inputs and bars. `heading` (petrol) for screen titles and people's names, `ink` for main text, `text-secondary` for supporting text, `text-muted` for fine print. `brand-blue` is the only action color: filled buttons, links, selected states and focus. Green means done or verified (`success`, `success-tint`). Yellow (`warning-tint`) is for consent and placeholder notes only. `brand-green` and `brand-blue-logo` are logo colors, decorative only.

**Type.** Space Grotesk (`display`) for screen titles and big moments; Inter (`sans`) for everything else. One `h1` per screen. Body is `body-lg` for intros and `body` inside cards. Labels are `label` (14/600). Both fonts load from Google Fonts:

```html
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@600;700&display=swap" rel="stylesheet">
```

**Layout.** Mobile first at `size-screen` (390px). Every web screen has three parts:
1. **Address bar + header**: Wi logo, the screen's header label (`header-title`) and a 6px progress bar (`border-subtle` track, `brand-blue` fill).
2. **Scrolling content**: `space-5` side padding, about 20–22px between sections.
3. **Sticky footer**: white, `border-subtle` top hairline, `shadow-footer`, holding the main button (and at most one quiet link under it).

The screen is `w-full max-w-screen-mobile` (390px on wide displays, never wider than the phone: a 375px phone shows it whole, nothing is cut). The tab screens of the chats area add a fourth part under the footer: the `TabBar` (React: the `nav` prop of `Screen`). Chat, expert profile and login screens have none. A list of full-width rows (the chat list) uses `flush` (React: the `flush` prop of `Screen`): no side padding and no gap, so the rows run edge to edge.

**Shape.** Inputs and small buttons `radius-md`, main buttons `radius-lg`, cards `radius-xl`, tags and badges `radius-pill`. Cards use a 1px `border-subtle` border rather than shadows; shadows are for the few raised hero cards only.

**States.** Selected = `tint-selected` fill + `border-emphasis` (1.5px) `brand-blue` border. Connected or verified = `success-tint` fill + `success-border` + a green tick. Disabled main buttons = `disabled-fill` with a one-line hint under them saying what's missing ("Enter your 10-digit mobile number").

**Motion.** Small and purposeful: content pops in (fade + 8px rise, 0.3–0.45s), spinners while waiting, a tick that scales in when done, a soft pulse around the Wi logo while AI works. Respect `prefers-reduced-motion`.

## Iconography

**[Lucide](https://lucide.dev)** line icons: 24×24 grid, 1.75px stroke, round caps and joins, `currentColor`, 20px by default. The set and its sizes are in `components/Icons/README.md`; add an icon there before a screen uses it. Icon tiles are 36–44px squares with `radius-md` on `tint-blue` with `brand-blue` icons. Never use emoji as icons. Third-party marks (Google, LinkedIn, Plaid, YouTube) are not redrawn: use a generic icon plus the name in text.

## Third-party screens

Google sign-in, Plaid bank linking and similar flows are shown by the provider itself. In designs, use a clearly labelled placeholder ("Placeholder for Google's own sign-in screen") — never a copy of their UI.

## Accessibility

- Text meets 4.5:1 on its background (3:1 for 24px+). `brand-green` and `brand-blue-logo` fail on white, so never use them for text.
- Touch targets are at least `size-touch` (44px). One accepted exception: the × that removes a value chip is 30px, so chips stay compact in a wrap of many (see Chip).
- Real `<button>`, `<a href>`, `<input>` with `<label>`. Icon-only buttons get `aria-label`.
- Status changes ("Number verified", "Reading code from Messages…") sit in `aria-live="polite"` regions.

## Chats

The chat app (user ↔ AI twin ↔ expert, and the Wi agent) adds a few foundations:

- **Chat surface.** Messages sit on `chat-surface`, a light grey. Mine: `chat-bubble-mine` (a very soft blue tint) with `chat-bubble-mine-ink` text (the same `ink` as theirs), on the right. Theirs: `chat-bubble-theirs` with a `border-subtle` hairline, on the left. In the expert's own view the twin and the expert are on the right.
- **AI is labelled** in chat: to the expert, every twin message has the "AI twin" tag (no AI icon); to the user, the expert's name and a small `SparkleIcon` by the time (D23). The expert in person has no tag.
- **Ticks** use their own tokens (`tick-*`), one set that passes 3:1 on white, on my bubble and on `chat-surface`. Colour is never the only signal.
- **Unread** is a `unread-badge` circle; **Switch off** is `switch-off`; overlays use `scrim`.
- **Connection.** When the live connection is down, a `ConnectionBanner` ("Connecting…", `warning-tint`) sits right under the header; messages typed meanwhile keep their clock.
- **One chat** (E14): `ChatScreen` frames it (header, `MessageList`, `Composer`, no TabBar); the twin's text is `ChatMarkdown` (safe, no HTML); `NewMessagesButton` offers a new message while you read older ones. Message text on the user side is the twin's Markdown or plain text; times are `HH:mm`. **Expert's side** (E15): the user's bubbles on the left (no name), the twin ("AI twin") and the expert's own on the right with the user's read ticks; the header's twin switch can be disabled with the reason in the Composer's notice strip.
- **Profile and consultations** (E16): the ⋮ menu opens the `Sheet` "Consultations with {First name}" made of `ConsultationRow`s (one open at a time: "Book N min" with Cancel / OK) and the expert's profile (`ScreenHeader` with a back arrow, `ProfileHeader`, `ProfileSection`s; one "Verified by Wi" `Badge` under the name when the expert is verified, none per expertise, and only the expertises Wi backs). The twin's proposal of three times is `SlotOptions` in the bubble's `footer`; once one is picked they lock and it is marked.
- **Safe area.** Bottom bars (TabBar, Composer, Sheet) pad with `env(safe-area-inset-bottom)` (utility `pb-safe`, needs `viewport-fit=cover`). Content that scrolls to the screen's bottom edge (Sheet) uses `pb-safe-6`: `space-6` plus the safe area.
- A development-only showcase of all of it, at phone width, lives in the front at `/experts/ui` (`src/app/ui/page.dev.tsx`; not part of the production build).

## Calendar

With `EXPERT_CALENDAR_ENABLED`, Calendar shows the expert's 1:1 consultations and their availability; without the flag, none of these screens exist.

- **The tab:** `NextConsultationCard` (the next one, blue border, "STARTING SOON" within 10 minutes; its action becomes Join while the Meet room is open), `WeekStrip` (Mon–Sun, a dot on days with consultations) and `AgendaRow` (time · name · duration · price, "New" / "Canceled" via `Badge`).
- **Joining:** `JoinCard` (D41) is the disabled room before it opens, the Meet link while open, and the ended/canceled lines; it uses the server's `seconds_*`, never the device clock.
- **Availability:** `DayChips` (Mon…Sun), `TimeRangeField` (From / To in 30-minute steps), max per day, minimum notice and days off. The saved time zone is shown under the hours ("Times in America/New_York") and rules every time in Calendar, even if the user's zone changes later.
- **A consultation:** `StagePills` (Prepare · Join · Review as indicators), client and topic, price with the "simulated" note (D22). No brief, tasks or earnings in v0.
- **Twin's "To teach":** up to three `ToTeachRow`s, one action each (Teach, Review, Check); the total is the Twin tab's badge.
- Times arrive formatted from the server in the saved zone; money arrives formatted too. Nothing in these screens uses a date, a time zone or a currency by itself.

## Components

Button (incl. Compact) · TextAction · TextField · TextArea · VoiceInput · PhoneField · LinkField · AddField · ChipField · ConsentCheck · PriceRow · OtpInput · Chip · Badge · InfoTip · Avatar · SelectableCard · ProfileMatchCard · NavRow · SetupSteps · NudgeCard · ChangeNotice · ExpandableText · ChatBubble · TrustNote · Callout · ScreenHeader · Logo · Screen · Spinner · ProgressSteps · Icons · and for chats: ChatHeader · ChatListHeader · ChatListItem · ChatListSkeleton · SelectionBar · Ticks · TypingIndicator · SystemMessage · Composer · ConnectionBanner · ChatScreen · MessageList · NewMessagesButton · ChatMarkdown · Switch · Menu · Sheet · TabBar · InfoCard · ComingSoon · ConsultationRow · SlotOptions · ProfileHeader · for the twin training: QuestionGrid · AnswerChoice · GroundingNote · ProposedRule · PromptChips · AddSourceSheet · SourceRow · LearnedItem · ToTeachRow; and for Calendar: NextConsultationCard · WeekStrip · AgendaRow · StagePills · DayChips · TimeRangeField — each with a live preview and guidelines in this system. The React implementation lives in the Wi Experts front (`src/components/ui/`).

## Changes and source of truth

This folder lives inside the Wi Experts front repo and is the source of truth. When a screen needs a new pattern, token or rule, add it here in the same change (tokens.json + tokens.css + the component README + manifest.json). `api/` is generated by the design canvas export: regenerate it there, don't hand-edit it.

## Assets

The Wi logo (blue "W", green dot on the "i") and the sign-up QR code live under Logos. Use the logo at 28px in screen headers and 40–66px in hero moments; give it clear space of half its width. The React wrapper is `Logo`; the design-system canvas cover is `Cover` (`components/Cover/README.md`), not a product component.

`landing.css` (user app only): the visitor's landing (`.wl-*`), after `site/` landing-v3. Its type roles are the
`--text-landing-*` tokens; the message box and buttons are the same `.wi-composer`, `.wi-send` and `.wi-btn`.

Landing widths (window width; two steps only, add no others). The open chat takes 390px, so with it the
two-column step comes at 1200 and the card step at 1600.

| Window | Layout | Expert cards in view | Chat |
|---|---|---|---|
| up to 799 (phone) | one column, message box fixed at the bottom | 58% wide each | bottom sheet |
| 800 to 1199 | two columns (one with the chat open) | 3.25, never under 200px | left panel |
| from 1200 | two columns | 4.25 | left panel |
