# SetupSteps

The expert's way to being bookable and paid, as one card of 3 rows: **Your profile → Get verified → Get paid**. It's the core of the Expert area.

- One card (`surface-card`, `border-subtle`, `radius-xl`), rows split by a `border-subtle` line. Each row: a 32px marker, title (`label`), one line of detail (`caption`), and a chevron when it opens a screen.
- States:
  - **done**: green tick marker; detail in `success-ink` says the result ("Payouts to UPI · ar•••@okhdfc").
  - **next**: `brand-blue` numbered marker, row on `tint-selected`, detail in `brand-blue` with the time it takes ("About 3 min · so people can book you"). Only one row is next.
  - **review**: clock on `tint-blue`; detail says who's checking what ("NMC check in review").
  - **later**: grey dashed-ring number, `text-muted`, a small lock instead of the chevron, not tappable. Detail says when it opens ("Opens once you're verified").
- Rows are at least `size-touch` tall. Steps follow the real order of the business: no skipping ahead to payouts before verification.
- Pair it with one NudgeCard above (the reason to do the next step) and the next step's action as the footer button.
