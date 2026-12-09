# SlotOptions

The times the twin proposes **inside its message** when a consultation is being booked (simulated): up to three, fewer when the expert has fewer free. It goes in the `footer` of the twin's `ChatBubble`, under the text "Pick the time that suits you best."

- Full-width buttons (one per time), 44px tall, `radius-lg`, with the label the server wrote already formatted ("Tue 8 Dec, 10:00 AM"), in `label` / `ink`, on `surface-card` with a 1px `border-control` (hover: `brand-blue`).
- Under them, in `caption` / `text-muted`: **"Times shown in {zone}"** (the IANA name the server used).
- **After one is picked** (or while its answer is on the way): all of them are disabled; the picked one is **marked** with a check and a 1.5px `brand-blue` border on `tint-selected`; the others turn `disabled-fill` / `disabled-ink`. The chat then gets the system line "Consultation booked: …".
- **Failure**: a line in `caption` semibold / `warning-ink` under the buttons ("We couldn't book that time. Please try again."), and the buttons are available again.
- **Taken while choosing** (`slot_taken`): the server marks this proposal expired and sends a fresh one; this message's buttons stay disabled with "These times are no longer available." under them, and the new message ("That time was just taken. Here are new times.") arrives right after.
- **Expert's view**: the same times, all disabled (only the user picks).
