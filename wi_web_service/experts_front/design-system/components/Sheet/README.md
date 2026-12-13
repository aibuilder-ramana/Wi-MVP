# Sheet

A bottom sheet over the screen: what the app calls a modal (for example "Consultations with {First name}"). It rises from the bottom, as wide as the phone frame, with `radius-xl` on its top corners.

- Built on the native `<dialog>` opened with `showModal()`, so the browser gives us the right behaviour: focus is **trapped** inside, the page behind is inert, **Escape** closes, and the focus goes back to the button that opened it.
- A click on the `scrim` (`--scrim`, ink blue at 45%) closes it. The ✕ button (44px, `aria-label="Close"`) closes it.
- Title in `h3` / `ink`, also its accessible name (`aria-labelledby`). Content scrolls inside; the sheet is at most 11/12 of the screen tall; the content ends with `space-6` of breathing room plus the phone's safe area (utility `pb-safe-6`), so the last row never touches the screen's bottom edge.
- Content patterns: a table of rows where tapping a row expands it downwards (title "Book 45 min" and the buttons **Cancel** / **OK**, as in the Consultations modal): these are **ConsultationRow**s, one open at a time. Put the primary action last. With no rows: "No consultations yet.". While the list loads, a spinner; if it fails, one line and a **Try again** button. If **OK** fails the sheet comes back with the row still open and a line in `caption` semibold / `warning-ink`.
