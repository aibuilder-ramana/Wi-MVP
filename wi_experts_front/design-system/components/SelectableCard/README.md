# SelectableCard

A whole card that is one tap target: profile matches, services, payout types, connected accounts.

- Base: white, 1px `border-subtle`, `radius-xl`, 12–16px padding, avatar or 40–44px icon tile on the left.
- **Selected**: `tint-selected` fill, 1.5px `brand-blue` border, a 24px blue tick circle on the right; `aria-pressed` or `aria-checked`.
- **Connected / done**: `success-tint` fill, `success-border`, green tick, and a short line saying what's connected.
- Keep it one line of title + one line of detail; truncate long headlines with an ellipsis.
