# NudgeCard

One concrete reason to take the next step, told with the expert's own numbers. Above SetupSteps in the Expert area.

- Card: `surface-card`, `border-subtle`, `radius-xl`, `shadow-lift`, 16px padding. Icon tile + one-line title (`label`), then the number that matters in `h1` (optional), one or two sentences in `body` `text-secondary`, and optional fine print in `caption` `text-muted`.
- Use their real data: their field ("cardiology"), their own price ("₹3,600 missed" = 3 requests × their 30-minute price). Never invent urgency or numbers in production; in demos, the fine print says so ("Demo: simulated requests").
- One per screen, matching the next step: missed requests while not verified; "We're checking your registration" while in review; "₹1,200 waiting" while payouts are missing. Nothing once everything is done.
- The card has no button: the action is the footer button.
