# ProfileMatchCard

"Is this you?": a profile Wi found (LinkedIn by name), big enough to recognize yourself at a glance.

- `radius-xl`, 16px padding. An `type-overline` label in `brand-blue` ("BEST MATCH ON LINKEDIN") with an optional badge on the right ("Demo profile").
- Avatar **lg** (60px), the name in `h3`, the headline in `body` / `ink-strong-blue`, the place in `caption` / `text-muted`.
- Display only: no button inside. The confirmation is the footer CTA ("Yes, that's me").
- **Selected** (`border-emphasis` `brand-blue`, `tint-selected`) while that CTA confirms this profile; back to the default card (`border-subtle`, white) once the person starts typing another URL.
