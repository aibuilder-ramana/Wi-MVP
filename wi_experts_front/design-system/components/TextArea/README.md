# TextArea

A multi-line TextField for open answers ("Tell us about you", corrections to the AI twin).

- Same as TextField: `border-control` border, `radius-md`, 16px `ink` text, `surface-card` fill, `caption` / `text-muted` helper.
- 3–6 rows, no resize handle. Padding 12px × 14px.
- Always has a label. When the screen title already asks the question, the label may be visually hidden (still read by screen readers); never placeholder-only.
- Voice input (**VoiceInput**, above the TextArea) adds its transcript to the TextArea so it can be edited; the placeholder then reads "Or type here…".
