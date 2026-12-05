# PriceRow

One line of a price list (consultation lengths). Rows stack inside one card — "Your consultations" — that is **both the summary of what the expert offers and where they edit it**.

- Left: a 24px checkbox (`radius-sm`; on = `brand-blue` fill with a white tick, off = white with a `border-emphasis` `border-control` border) and the label in `label` ("30 min"). The checkbox and label are one 44px tap target.
- Right, when ticked: the price in its own field (`h3`, ₹ + amount + 16px pencil in `brand-blue`), 44px tall, `radius-md`, `border-control`, editable in place, Indian digit grouping.
- When off: the whole row in `text-muted`, the price shown as plain text (Wi's suggestion), so the expert sees what they'd charge.
- No second line: no "Wi suggests", no "Your price". The prices themselves are guide enough (the screen's intro says where they come from). Only an error adds a line, in `error-text`.
- Rows are separated by `border-subtle` dividers. The card's header: `type-overline` "YOUR CONSULTATIONS" and a count on the right ("2 offered"). Last line: a TextAction "Add other length" that opens an AddField (numeric).
