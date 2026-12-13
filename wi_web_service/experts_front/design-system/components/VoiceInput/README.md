# VoiceInput

"Tap to talk": record a voice answer that becomes editable text. WhatsApp-style while recording, so it's always obvious the mic is live.

- **Idle**: a full-width button, `size-button`, `radius-lg`, white with a `border-emphasis` `brand-blue` border, mic icon + `button` label in `brand-blue` ("Tap to talk"). It sits between the ideas and the TextArea, whose placeholder becomes "Or type here…".
- **Recording** replaces the button with a card (`radius-lg`, `border-control`, white, 12px padding):
  - Row 1: a pulsing 8px `danger` dot + the timer (`label`, `text-secondary`, tabular) · the **waveform**: 2px `brand-blue` bars with 1px gaps, 28px track, running right to left (newest sample at the right edge, nothing drawn where there's no audio yet). The bar count follows the track width.
  - Row 2: discard (trash, 44px, `text-secondary`) · pause (52px `danger` circle with a pulsing halo, white pause icon) · done (44px `brand-blue` circle, white tick).
  - One `caption` line under it: "It stops by itself when you stop talking." → "We can't hear you. Check your microphone." in `danger-text` after 5s without sound.
- **Paused**: dot stops pulsing, waveform freezes in `text-muted`, the pause button becomes a mic ("Paused. Tap the mic to go on.").
- **Stops by itself** after 3.5s of silence once the person has talked (and at 3 minutes). Nothing is sent if no voice was heard ("We didn't hear anything. Try again, closer to the mic.").
- **Transcribing**: the same box with a spinner, "Writing down what you said…". The text is **added** to the TextArea (never replaces what's there) so it can be edited.
- Errors inline in `error-text`, always with a way out ("…or type instead").
- The footer CTA is disabled while recording or transcribing.
