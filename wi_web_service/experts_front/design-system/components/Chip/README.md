# Chip

Chips pick from a short set or show removable values.

- **Choice chips** (one or many of 2–5 options): 44px tall, `radius-md`, in an equal-width grid. Selected = `brand-blue` fill with white text; unselected = white with `border-control`. Use `role="radio"`/`aria-checked` for single choice.
- **Value chips** (skills, industries): pills in `tint-blue` fill, `text-chip` text in `label` style, an × button to remove. **The × is 30px on purpose** — an accepted exception to the 44px touch target, so a wrap of many chips stays compact; leave the gap between chips (8px) so neighbours aren't hit by mistake. No fixed height: the × sets it (30px). Read-only chips (no ×) keep the same padding.
- "Add" chips use a dashed `border-dashed` pill with a + icon, for lists that stand alone (consultation options). In a card section with a label ("EXPERTISE", "MORE"), adding is a **TextAction** on the label line, aligned right ("Add expertise", "Add +"), which opens an **AddField** under the chips.
