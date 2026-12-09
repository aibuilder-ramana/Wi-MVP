# AgendaRow

One consultation of the Calendar agenda: **time · name · duration · price**, one line per row.

- `surface-card`, `radius-xl`, 1px `border-subtle`; the whole row is a 44px button when `onOpen` is given (`aria-label` comes from the row's own text). No chevron: the row itself is the target.
- Left: time in `label` / `ink`, tabular numbers, fixed column. Middle: name in `label` / `ink`, one line, and duration in `caption` / `text-secondary`. Right: price in `label` / `ink`, tabular numbers.
- **New** (`status="new"`): a `Badge variant="new"` ("New", filled `brand-blue`) after the name; it means the expert has not opened the consultation yet.
- **Canceled** (`status="canceled"`): a `Badge variant="canceled"` ("Canceled"), name and price in `text-muted`, name struck through.
- Prices arrive already formatted from the server; never format money in the row.
