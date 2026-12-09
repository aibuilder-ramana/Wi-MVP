# Cover

The cover of the design-system canvas, not a product component. It introduces the system with the name
**Wi Design System** and the tagline **"Calm blue, one thing per screen, and Wi does the typing."**

- Format: a 960×300 card (`preview.html`, `@dsCard height=300`). The name is `display` in `ink`; the tagline is
  `caption` in `text-muted`.
- The right half is built with the brand shapes: a `brand-blue` slab, `ink` and `tint-blue` blocks, a `brand-green`
  disc and `tint-blue` dots; `radius-xl` corners, `radius-pill` discs and `space-5` gaps. It uses the tokens
  `surface-page`, `brand-blue`, `ink`, `tint-blue`, `brand-green`, `font-display`, `font-sans` and `text-muted`.
- Do not reuse it as a product screen or a hero: it is the canvas cover only. A product hero uses the `Logo` and a
  `ScreenTitle` inside a `Screen`.
