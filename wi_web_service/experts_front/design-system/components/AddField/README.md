# AddField

A one-line input to add an item to a list (expertise, topics). Opened by the list's TextAction ("Add expertise", "Add +").

- Same box as TextField: `size-input`, `radius-md`, `border-control`, white, 16px `ink` text.
- **No visible label**: the placeholder says what to type ("Add expertise", "Add a topic/interest") and is also the accessible name. The TextAction that opened it already gives the context.
- **A + button inside the field, on the right** (44px, `radius-md`), because mobile keyboards don't make "Enter" obvious. It's off (`disabled-fill` / `disabled-ink`) until the text has **3 characters** (so "UPI", "SEO" or "M&A" fit), then `brand-blue` with a white icon. Enter adds too.
- After adding, the field stays open and empty for the next item. Escape, or leaving it empty, closes it. Duplicates (any case) are ignored.
- The button doesn't take focus, so the keyboard stays open.
