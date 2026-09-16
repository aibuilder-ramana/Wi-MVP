# Screen flow (ported from design/Wi-MVP.dc.html)

Source of truth: the `Component` class's `state` object and `renderVals()` method in
`design/Wi-MVP.dc.html` (script block near the end of the file). This doc is the human-readable
translation used to build the Compose screens in
`mobile/android/app/src/main/java/com/wi/app/ui/screens/`. If the design file changes, update
this doc in the same pass.

## Navigation state

One field drives top-level navigation: `screen ∈ {splash, phone, otp, meet, privacy, home}`.
Within `home`, `tab ∈ {assistant, chats}` plus a handful of overlay flags (`briefMenu`,
`briefGallery`, `importOpen`, `osPrompt`) that stack on top.

## 1. Splash

- Plays `wi_transition` (gif) at ~88% width.
- After 2.9s: freezes to the static `wi_logo` mark (`splashFrozen = true`).
- After 3.6s: auto-navigates to `phone`, unless already navigated away.
- Tapping anywhere jumps to `phone` immediately.
- Three pulsing dots at the bottom throughout.

## 2. Phone number

- `wi_wave` mascot, headline "Enter your phone number".
- Mock US country code (+1) and a fixed placeholder-style number — this screen never actually
  reads the SIM or sends a real phone number anywhere in this MVP.
- "Next" → `screen = otp`, and starts the fake-SMS timer (see below).

## 3. OTP verify

- `wi_thumbsup` mascot, headline "Enter the code".
- **Simulated SMS**: 1.5s after entering the screen, "SMS arrives" (`smsIn = true`), then one
  digit fills in every 260ms until all 6 are filled. 650ms after the 6th digit, auto-navigates to
  `meet`. "Resend code" restarts the same simulated timer.
- This entire flow is fake by design (no real SMS/OTP backend in this MVP) — if real phone
  verification is ever needed, it replaces this timer, not the UI shape around it.

## 4. Meet Wi (name)

- `wi_logo`, headline "Meet Wi.", single text field for first name.
- "That's me" is disabled until the name field is non-empty.
- On submit, name is persisted (see `storage/schema.sql` → `user_profile`) and `screen = privacy`.

## 5. Privacy

- `wi_zoom` mascot, three static info cards: on-device storage, "never stored or trained on",
  user stays in control (grant/revoke per source). These are static copy, not dynamic state.
- "Let's go" → `screen = home`.

## 6. Home

Persistent header: `wi_logo`, a green "ready" status pill, and an avatar showing the user's
first-name initial. Below it, two tabs selected via two circular buttons at the bottom
(`pickAssistant` / `pickChats`).

### 6a. Assistant tab

- "Personalize Wi" promo card, shown until the user has completed an import at least once
  (`showPromo = !imported`) — tapping it opens the Import sheet (§6e).
- Chat log: a fixed welcome message from Wi, then the running conversation
  (`ChatMessage` rows — see schema). User bubbles right/green, Wi bubbles left/white.
- A three-dot "thinking" indicator shows while a brief/response is being generated.
- Auto-scrolls to the newest message.
- Input bar: static "Ask Wi anything" placeholder + mic icon (decorative in this MVP) + a
  sparkle button that opens the Brief quick menu (§6c) if closed, or the gallery if the menu is
  already open.

### 6b. Chats tab

- Two static sections, "Brewing" (live threads) and "Cooling" (cooling threads), each rendering
  a fixed list of mock group-chat summaries. No interactivity beyond scroll in this MVP — these
  are illustrative placeholder content, not backed by real device threads.

### 6c. Brief quick menu

Popup anchored near the bottom nav. Lists the user's custom briefs (from `custom_brief` table)
followed by four fixed briefs (Day Ahead, Yesterday's Recap, Travel Brief, Monthly Spending), and
an "All Wi Briefs" row that opens the full gallery (§6d). Tapping any brief runs it (§6f).

### 6d. Brief gallery (bottom sheet)

Two views:
- **List**: "Your briefs" (custom, if any) → "By Wi" categorized grid (Your day / Money /
  Meetings & travel), plus "Brew a brief" to switch to Create.
- **Create**: name field, source chips (multi-select: Messages, Emails, Calendar, Contacts,
  LinkedIn, Bank/UPI), cadence chips (single-select: Morning, Evening, Weekly, On demand),
  free-text instructions. "Create & run brief" is disabled until name + instructions are both
  non-empty; on submit it saves a new `custom_brief` row and immediately runs it (§6f).

### 6e. Import sheet

Bottom sheet with three steps:
1. **Sources** — toggle Messages / Contacts (both on by default); "Import" disabled if neither
   is selected.
2. **OS permission prompt** — a Compose dialog styled like an iOS system permission sheet
   ("Wi" Would Like to Access Your Messages & Contacts / Don't Allow / Allow). This is UI theater
   in this MVP, not a real `ContactsContract`/SMS permission request — see §7.
3. **Importing → Done** — a progress bar that advances over ~2.5s with a phase label ("Reading
   messages" → "Reading contacts"), then a done screen with a one-line summary and "Done" to
   close the sheet. No data is actually read from the device; see §7.

### 6f. Running a brief

Whether triggered from the quick menu, the gallery, or "Create & run brief": append a user-turn
message with the brief's label, show the thinking indicator, call into
`ai/PythonBridge.kt` → `wi_agent.briefs` / `wi_agent.llm_client` with the "Wi" system prompt and
the brief's instruction text, strip any markdown the model produced, and append the result as a
Wi-turn message. All messages persist to `chat_message` (§ schema).

## 7. What's simulated on purpose (not yet real)

These match the original mockup's own "Demo mockup" framing and are intentionally out of scope
for this pass — tracked here so they're not silently mistaken for finished features:

- **OTP/SMS verification** — timer-based fake, no real telephony.
- **Contacts/Messages import** — the sources/permission/progress UI is real and functional, but
  no `ContentResolver` query or SMS read actually happens; `imported_contact` / `imported_message`
  tables exist in the schema but stay empty until this is implemented.
- **Chats tab thread list** — static mock content, not derived from real device conversations.
- **Push notifications** — `services/backend`'s `PushTriggerController` is a stub with no real
  APNs/FCM wiring yet.
