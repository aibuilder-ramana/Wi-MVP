# TextAction

A quiet text button inside a card: "Edit", "Add expertise", "Add +", "More ▾" / "Less".

- `action-text` (13px, 600) in `brand-blue` (hover `ink`). Optional 14px line icon **after** the label: "Add +" (a one-word label needs the + to read as an action; "Add expertise" doesn't), "More ▾".
- It sits **on the line it acts on, aligned right**: "Edit" vertically centered on the expert's name; "Add expertise" on the "EXPERTISE" label line (that row gets 3px of bottom padding); "More / Less" right under clamped text.
- It never makes that line taller: the 44px hit area (`size-touch`) comes from a `::before` 12px above and below the text.
- Use it for in-card actions of low rank. Moving forward is a Button; adding to a list in a card is a TextAction on the list's label line (not an "Add" chip at the end of the chips).
- Disabled: `disabled-ink`, not-allowed cursor (e.g. "Add another duration" while the current one has an error).
