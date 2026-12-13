# StagePills

Prepare · Join · Review: where a consultation is right now, as three pills.

- Three equal-width pills in a row (`ol`, 8px gap). `tag` type, `radius-pill`, 12px × 6px padding, all with the same 1px border (the active one included) so they share one height, and the label centered with flex.
- **Current pill**: `brand-blue` fill with white text, and `aria-current="step"`. The others: `surface-card` with a `border-subtle` border and `text-secondary`.
- The stage is computed from the clock (not tapped): `before` = Prepare, `now` = Join (from 10 minutes before until the end), `after` = Review.
- In v0 they are indicators only: the component has no interaction.
