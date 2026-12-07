# TypingIndicator

The "thinking" state of the AI twin: a spinner inside the twin's own bubble while its reply is generated. The reply then appears complete (no streaming yet).

- 18px spinner in `currentColor` (`ink` in both bubbles), with a screen-reader text "AI twin is thinking" in a `role="status"` region.
- It lives **inside** a ChatBubble (`thinking`), under the usual sender line (name + AI twin tag), so the message is labelled as AI from the first moment. The header says "typing…" at the same time.
- Never use it for page loading; use the Button's busy state or the ProgressSteps for that.
- Motion respects `prefers-reduced-motion` (the spinner slows to a still frame).
