# ConsentCheck

One whole-row checkbox for the terms and the privacy notice: the row is the tap target, the box is a native checkbox.

- Base: white card, 1px `border-subtle`, `radius-xl`, 16px padding, 20px native checkbox. The whole row is a `<label>`, so tapping the text toggles it.
- **Checked**: `tint-selected` fill and 1.5px `brand-blue` border, the same selected state as a card. The native box keeps the browser's focus ring (`accent-brand-blue`).
- Text is `body` in `text-secondary`; links inside it (Terms, Privacy Notice) stay `brand-blue` underlined and don't toggle the box.
- Use it on the first onboarding screen; the main button stays disabled until it is checked. One per screen.
