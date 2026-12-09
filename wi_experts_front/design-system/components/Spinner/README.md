# Spinner

A small circular loading indicator. It inherits `currentColor`, so the parent decides the color; it is decorative and
the status text next to it carries the meaning.

- Sizes: **12–16px** inside badges, chips and icon tiles; **16px** in a busy Button; **18px** in TypingIndicator;
  **24px** on a page or a full-screen load. `size` prop, default 16. The size is a usage value, not a token; the
  color always comes from the parent (`text-brand-blue`, `text-ink`, `text-white` on a filled button).
- `aria-hidden="true"`: never the only signal. The accessible status is the text beside it ("Connecting…",
  "Your twin is thinking…", "Reading your profile…"), usually in an `aria-live="polite"` region.
- Animation `wiSpin` 0.8s linear; `prefers-reduced-motion` slows it to a still frame (globals.css). Do not build a
  second spinner: Button, TypingIndicator, ConnectionBanner, VoiceInput, Sheet, MessageList and ProgressSteps use
  this one.
