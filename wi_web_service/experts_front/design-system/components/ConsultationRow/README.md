# ConsultationRow

One consultation the expert offers: its duration ("45 min") and its price ("₹1,500", "$40"). It has two forms.

- **In the Consultations sheet** (`onToggle` given): a row with `surface-card`, 1px `border-subtle`, `radius-xl`; duration on the left and price on the right in `label` / `ink`, then an 18px chevron in `text-muted`. The whole row is a 44px button (`aria-expanded`). Tapping it **opens the row downwards** (the chevron turns down and the border becomes `brand-blue`): the title **"Book 45 min"** in `label` and, right under it, two compact buttons, **Cancel** (secondary) and **OK** (primary, last). **Only one row is open at a time** (the sheet decides). **Cancel** closes the row; **OK** closes the sheet and starts the simulated booking in the chat.
- **On the expert's profile** (no `onToggle`): the same row without chevron or buttons, only duration and price.

Price text arrives already formatted from the server; never format money in the screen.
