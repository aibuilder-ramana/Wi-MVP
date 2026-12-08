# QuestionGrid

The 2×2 quadrant of questions the twin proposes to train on (D24).

- Four questions, two equal columns, `gap-2`; each one is a whole tap target (`min-h-32`, `radius-md`, `body`).
- The text is capped at **three lines** (`line-clamp-3`); the full question is in the tooltip? No: keep each question short, the twin writes them.
- States: **default** (white, `border-control`), **selected/tapped** (`tint-selected` fill, `border-emphasis` `brand-blue`), **disabled** (`disabled-fill`, `disabled-ink`, no border).
- Use it in the Twin tab under "Pick and confirm"; tapping a question opens its 2–3 candidate answers. Never use it as a navigation grid.
- Accessible name: "Questions to train your twin"; each button uses `aria-pressed`.
