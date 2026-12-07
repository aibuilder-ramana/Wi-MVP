# Switch

An on/off toggle for something that takes effect at once: the AI twin in one chat, or in all chats.

- Track 48 × 28 (`radius-pill`): **on** = `brand-blue`, **off** = `switch-off` (3.8:1 on white, so the control is visible without colour alone: the white thumb also moves left/right). Thumb 24px `surface-card` with `shadow-footer`.
- The label is part of the button (`label` / `ink`), on the left; the switch on the right. The whole row is the tap target, at least `size-touch` (44px) tall. `hideLabel` keeps the label for screen readers only when the screen already says it (the chat header shows a visible "AI twin" next to it).
- Accessibility: a real `<button role="switch" aria-checked>`; Space and Enter toggle; focus ring `brand-blue` 2px; disabled = 50% and `not-allowed`.
- It never opens a confirmation. Changing the twin writes a system message in the chat, which is the confirmation.
