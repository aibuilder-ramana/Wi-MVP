# AnswerChoice

One candidate answer in the training, with where it came from and the two taps that judge it.

- **Origin** at the top, as `GroundingNote`: "From your sources", "From your teaching" or "General knowledge".
- **Text** in `body`, up to a few short paragraphs.
- **The two taps:** a 44px ✓ button ("Mark as correct") and a 44px ✗ button ("Mark as incorrect"). They set `aria-pressed`; the selected one is filled green/red.
- **States:** default (white, `border-subtle`), correct (`success-tint`, `success-border`), incorrect (`danger` border), best (`tint-selected`, `border-emphasis` brand-blue).
- Once an answer is **correct**, "This one sounds like me" appears as a `TextAction`; when it is chosen as the best, the same words are shown as a blue caption.
- Use 2–3 per question; the expert marks every one before choosing the best.
