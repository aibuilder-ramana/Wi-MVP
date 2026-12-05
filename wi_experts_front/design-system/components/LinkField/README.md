# LinkField

A highlighted card for pasting a link (a public LinkedIn profile URL).

- Card: `radius-xl`, 16px padding, `tint-selected` fill, `border-emphasis` `border-selected` border. Label in `label` style ("Not you? Add your public LinkedIn URL").
- Input: `size-input`, `radius-md`, white, with an 18px link icon in `brand-blue`. Border `border-control` when empty, `border-emphasis` `brand-blue` while typing, `danger-text` on error.
- A 24px green tick (`success`) appears inside once the link is valid. Errors are inline `error-text`, shown after leaving the field, saying the expected shape ("Use your profile link: linkedin.com/in/your-name").
- Keyboard: `type="url"`, no autocapitalize or spellcheck.
- Typing here means "the match isn't me": the footer CTA switches from "Yes, that's me" to a disabled "Continue" that turns on when the link is valid.
