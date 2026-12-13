# Badge

Small pills that label a thing's status. Text only plus at most one 12–16px icon.

- **Required**: `tint-blue` / `brand-blue`. **Optional**: neutral grey / `text-secondary`.
- **New** (a consultation the expert has not opened yet): filled `brand-blue` with white text, so it stands out from the grey row. **Canceled**: neutral grey / `text-secondary`.
- **Fastest / AI suggested**: `ai-tint` / `ai-ink`.
- **Verified by Wi**: `success-tint`, `success-border`, `success-ink`, with the round green tick. Only shown after identity verification passes. In demos where the check is simulated, pair it with an InfoTip that says so ("Only shown after a real identity check"). On the expert's public profile it appears **once, under the name** (the expert is verified), never per expertise.
- **Credential** ("Registered doctor · NMC", "Licensed CPA"): `tint-blue-soft`, `border-info`, `ink-strong-blue`, with a 14px award icon in `brand-blue`. Only after Wi checked the registration against its public register. Goes next to Verified by Wi — that pair is the whole public trust signal (there are no tiers).
- **Optional**: on optional steps, above the title, together with a way out ("Skip for now").
- Style: `tag` type, `radius-pill`, 2px × 8px padding. Never more than two badges on one item.
- **No Silver/Gold tiers.** They were removed: an unverified expert isn't shown to people at all, so the only public signal is Verified by Wi (+ the credential badge).
