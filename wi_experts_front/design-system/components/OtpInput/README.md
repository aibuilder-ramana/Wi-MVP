# OtpInput

Six boxes over one real input (`autocomplete="one-time-code"`, `inputmode="numeric"`), so SMS auto-read and typing both work.

- Digits are visible as they are typed (`h2`, `ink`): a one-time code isn't a password, and people check it against the message.
- Filled boxes and the next empty box get a 1.5px `brand-blue` border; the rest `border-control`.
- While the code is being read from SMS, show "Reading code from Messages…" with a spinner, then "Number verified" in `success-ink`.
- Show the full phone number above the boxes with a "Change" link.
- Below the boxes, **one status line that never moves** (fixed `size-touch` height, `link-text`): "Didn't get it? Resend in 0:28" → "Didn't get it? **Resend code**" (`brand-blue` link) → "✓ Number verified" in `success-ink`. Only the text and color change, never the position.
