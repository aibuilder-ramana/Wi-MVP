# SlotOptions

The three times the twin proposes **inside its message** when a consultation is being booked (simulated). It goes in the `footer` of the twin's `ChatBubble`, under the text "Pick the time that suits you best."

- Three full-width buttons, 44px tall, `radius-lg`, with the label the server wrote already formatted ("Tue 8 Dec, 10:00 AM"), in `label` / `ink`, on `surface-card` with a 1px `border-control` (hover: `brand-blue`).
- Under them, in `caption` / `text-muted`: **"Times shown in {zone}"** (the IANA name the server used).
- **After one is picked** (or while its answer is on the way): all three are disabled; the picked one is **marked** with a check and a 1.5px `brand-blue` border on `tint-selected`; the others turn `disabled-fill` / `disabled-ink`. The chat then gets the system line "Consultation booked: …".
- **Failure**: a line in `caption` semibold / `warning-ink` under the buttons ("We couldn't book that time. Please try again."), and the buttons are available again.
- **Expert's view**: the same times, all disabled (only the user picks).
