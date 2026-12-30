# TextField

A label, a 40px (`size-input`, same as buttons) input and optional helper or error text, stacked with an 8px gap.

- Label above the field in `label` style; never placeholder-only.
- Input: `size-input`, `radius-md`, `border-control` border, 16px `ink` text (16px stops mobile zoom).
- Helper text in `caption` / `text-muted`; errors in 12.5px `danger-text`, written as what's wrong ("Account numbers don't match").
- Autofilled fields use the `autofill` background, as browsers do.
- Prefixes (₹, $) sit inside the field, not in the placeholder. Phone numbers use **PhoneField** (country code in its own box).
- Use the right keyboard: `type="tel"`, `inputmode="numeric"`, `autocomplete` hints (`tel-national`, `one-time-code`, `given-name`).
