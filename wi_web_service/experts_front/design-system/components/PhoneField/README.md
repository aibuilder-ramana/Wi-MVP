# PhoneField

Mobile number with the country code in its own box: India +91 by default, +1 for US numbers.

- Two boxes side by side, both `size-input` tall, `radius-md`, `border-control`: the country code (ISO code in a `tag` chip on `tint-blue` / `text-chip`, the dial code, a chevron) and the number.
- The country box is a native select under a styled face, so the phone's own picker opens.
- The number is formatted as it's typed (India `98765 43210`, US `(415) 555-0123`) and the placeholder shows that format. Pasting `+91 98765 43210` or `098765 43210` keeps only the national number.
- Validate per country and only complain once the number is complete, inline in `error-text` / `danger-text` and saying what's wrong ("Indian mobile numbers start with 6, 7, 8 or 9"). No red while typing.
- The disabled CTA hint says "Enter your mobile number" (not a digit count).
- Store the number in E.164 (`+919876543210`).
