# ChipField

A labelled list of one to five short values: a wrapping row of removable value chips with the AddField input under them.

- Built from the existing **Chip** (ValueChip: `tint-blue` pill, 30px ×) and **AddField** (44px input with the + button). No new visual pattern.
- Label is `label` in `ink`; the helper or the error sits under the field in `caption` / `error-text`.
- **Add**: 1–60 characters, no duplicates in any case, at most five values. A rejected value keeps the text in the field and shows one line saying why ("That one is already there.", "Use at most 60 characters.").
- When five values are there, the input disappears; the chips stay removable.
- Used by the v2 onboarding's "What's your main expertise?" screen.
