# Visual design systems of best-in-class web apps (2025-2026): teardown and shared patterns

Method note: most numbers below come from the live production CSS of each site's homepage or app shell. The bundles were downloaded on 2026-12-13 and searched for custom properties, `font-family`, `font-size`, `border-radius`, `letter-spacing`, `transition` and `cubic-bezier`. When a value is cited to a site's CSS, the source is that site's own bundle, linked as the homepage URL. Marketing-site CSS is not always the same as in-app CSS, and the notes say which one a value comes from where that matters. Frequency counts (for example "56x 14px") are how often a declaration appears in the downloaded CSS. They are a rough signal of what is used most, not an official scale.

## Q1. Per-product tokens: type, colour, spacing, radii, component sizes, app-shell layout

### Takeaway
The products converge strongly. They use a neutral, near-achromatic grey ramp (often with alpha variants), a single saturated accent, and a 4px base unit. UI text is 12-14px with 15-16px body text, and display headings carry tight negative tracking (about -2% to -6% of the font size). Radii are 4-8px for controls and 12-16px for cards, with full pills for primary CTAs. Sidebars are about 232-280px, reading columns about 640-768px (40-48rem, or 60ch), and UI transitions run about 150-200ms with ease-out curves. Brand personality comes from the typeface choice (custom sans plus an optional serif) and one accent hue, not from the grey system.

### Cited findings

#### Linear (app plus marketing; CSS from static.linear.app)
- **Fonts:** `--font-regular: "Inter Variable", "SF Pro Display", -apple-system…`. Also `--font-serif-display: "Tiempos Headline"`, `--font-monospace: "Berkeley Mono"`, and OpenType features `--font-settings: "cv01","ss03"`. — [linear.app CSS](https://linear.app)
- **Redesign blog:** Inter Display for headings and Inter for everything else. — [Linear: How we redesigned the Linear UI](https://linear.app/now/how-we-redesigned-the-linear-ui)
- **Font weights:** Non-standard variable-font weights: `normal 400`, `medium 510`, `semibold 590`, `bold 680`, `light 300`. — [linear.app CSS](https://linear.app)
- **Text sizes:** `tiny 10`, `micro 12`, `mini 13`, `small 14`, `regular 15`, `large 17`. — [linear.app CSS](https://linear.app)
- **Titles:** `title-1 17`, `title-2 21`, `title-3 24`, `title-4 32`px. A marketing variant defines `title1 2.25rem (36px)`, `title2 1.5rem`, `title3 1.25rem`. — [linear.app CSS](https://linear.app)
- **Most-used sizes and tracking:** 13px and 12px are the most frequent font sizes. Body letter-spacing is `-.003em`. — [linear.app CSS](https://linear.app)
- **Sidebar width:** `--sidebar-width: 232px` (also `280px` in a wider variant). — [linear.app CSS](https://linear.app)
- **Radius scale:** `4, 6, 8, 12, 16, 24` px plus `9999px` pills. 8px is the most common. — [linear.app CSS](https://linear.app)
- **Button heights:** `24 / 32 / 40 / 44` px.
  - Horizontal padding is `10 / 12 / 14 / 16 / 20` px.
  - Icon-to-label gap is `4 / 6 / 8` px.
  - Icon size is `12 / 16 / 18` px.
  - Button radius is `--radius-4` (or rounded pill).
  - — [linear.app CSS](https://linear.app)
- **Dark theme:**
  - Background levels: `bg-level-0 #08090a`, `level-1 #0f1011`, `level-2 #141516`, `level-3 #191a1b`. Marketing background is `#010102`.
  - Text: `fg-primary #f7f8f8`, `secondary #d0d6e0`, `tertiary #8a8f98`, `quaternary #62666d`.
  - Borders: `border-primary #23252a`, `secondary #34343a`, `tertiary #3e3e44`. Translucent borders are `#ffffff0d`/`#ffffff14`.
  - Accent: `#7170ff` (hover `#828fff`). Brand indigo is `#5e6ad2`.
  - — [linear.app CSS](https://linear.app)
- **Light theme:**
  - Backgrounds: `bg-level-0 #fff`, `level-1 #f8f8f8`, `level-2 #f4f4f4`, `level-3 #f0f0f0`.
  - Text: `text-primary #282a30`, `secondary #3c4149`, `tertiary #6f6e77`, `quaternary #86848d`.
  - Borders: `border-primary #e9e8ea`, `secondary #e4e2e4`, `tertiary #dcdbdd`. Lines are `#d4d4d6 / #eaeaeb / #f0f0f0`.
  - — [linear.app CSS](https://linear.app)
- **Status colours:** red `#eb5757`, green `#27a644`, orange `#fc7840`, yellow `#f0bf00`, blue `#4ea7fc`, teal `#00b8cc`. There is also a P3 variant `color(display-p3 …)`. — [linear.app CSS](https://linear.app)
- **Focus ring:** 2px wide with a 2px offset, in indigo. Hairline borders are `.5px` on high-DPI screens and `1px` otherwise. — [linear.app CSS](https://linear.app)
- **Motion:** Hover transitions are `background-color .15s` / `.16s` with `ease-out-quad cubic-bezier(.25,.46,.45,.94)`. A full Penner easing set is defined (`ease-out-quint (.23,1,.32,1)`, `ease-out-expo (.19,1,.22,1)` and others). The header is a translucent `#0b0b0bcc` (dark) or `#fffc` (light), meaning backdrop blur. — [linear.app CSS](https://linear.app)
- **Colour-system redesign:**
  - Theme generation moved from HSL to LCH ("perceptually uniform").
  - A theme now needs 3 variables (base colour, accent, contrast) instead of 98.
  - The team limited how much blue chrome feeds into the calculations, for a "more neutral and timeless appearance".
  - Text and icons were darkened in light mode and lightened in dark mode for contrast.
  - A contrast slider supports accessibility themes (shown at 30 vs 100).
  - The sidebar, tabs and headers were simplified to reduce visual noise, increase density and align icons and labels.
  - Karri Saarinen explored the design with "opacities of black and white". The global chrome is described as an "inverted L-shape".
  - — [Linear redesign blog](https://linear.app/now/how-we-redesigned-the-linear-ui)

#### Vercel (Geist design system; CSS from vercel.com)
- **Fonts:** Geist Sans for UI and Geist Mono for code. Geist Pixel display variants (Circle/Grid/Line/Square/Triangle) are now loaded on vercel.com. — [vercel.com CSS](https://vercel.com); [Geist typography docs](https://vercel.com/geist/typography)
- **Heading scale** (size / line-height / tracking, all semibold; some marketing overrides use weight 450):

  | Token | Size / line-height | Tracking |
  |---|---|---|
  | heading-72 | 72/72 | -4.32px |
  | heading-64 | 64/64 | -3.84 |
  | heading-56 | 56/56 | -3.36 |
  | heading-48 | 48/56 | -2.88 |
  | heading-40 | 40/48 | -2.4 |
  | heading-32 | 32/40 | -1.28 |
  | heading-24 | 24/32 | -0.96 |
  | heading-20 | 20/26 | -0.4 |
  | heading-16 | 16/24 | -0.32 |
  | heading-14 | 14/20 | -0.28 |

  Tracking works out to -6% of the font size at 40px and above, -4% at 24-32px and -2% at 20px and below. — [vercel.com CSS](https://vercel.com)
- **Copy scale (weight 400):** copy-24 24/36, copy-20 20/36, copy-18 18/28, copy-16 16/24, copy-14 14/20, copy-13 13/18. Mono variants exist. — [vercel.com CSS](https://vercel.com)
- **Label scale (single-line):** label-20 20/32, label-18 18/20, label-16 16/20, label-14 14/20, label-13 13/16, label-12 12/16. — [vercel.com CSS](https://vercel.com)
- **Button text (medium weight):** button-16 16/20, button-14 14/20 (the default), button-12 12/16 (only for tiny buttons inside inputs). — [vercel.com CSS](https://vercel.com); [Geist typography](https://vercel.com/geist/typography)
- **Most frequent sizes:** 14px (56x), 16 (39x), 13 (28x), 20, 24, 18, 12. — [vercel.com CSS](https://vercel.com)
- **Greys (pure achromatic HSL, 0% saturation):**
  - Light: gray-100 95%, 200 92%, 300 90%, 500 79%, 600 66%, 700 56%, 1000 9% lightness.
  - Dark: gray-100 10%, 200 12%, 300 16%, 400 18%, 500 27%, 600 53%, 1000 93%.
  - Backgrounds: light `background-100` = 100% (#fff) and `background-200` = 98%. Dark `background-100` = 4% (≈#0a0a0a) and `background-200` = 0%.
  - Alpha greys: light `#0000000d…#000000e8`, dark `#ffffff0f…#ffffffeb`.
  - — [vercel.com CSS](https://vercel.com)
- **Blue ramp:** 10 steps, defined in HSL, lab and oklch. blue-600 is `#0090ff` (dark `#51aeff`). blue-100 is `#f0f7ff`. blue-1000 is `#002453`. — [vercel.com CSS](https://vercel.com)
- **Layout and radius:** `--geist-page-width: 1200px`, `--geist-radius: 6px`. There is a spacing token set (`--geist-space-10x: 40px`, so a 4px base). — [vercel.com CSS](https://vercel.com)
- **Borders:** Borders are often drawn as shadows: `--ds-shadow-border-base: 0 0 0 1px #00000014` (light) or `#ffffff25` (dark). — [vercel.com CSS](https://vercel.com)
- **Elevation:** `--ds-shadow-2xl: 0 1px 1px #00000005, 0 8px 16px -4px #0000000a, 0 24px 32px -8px #0000000f`. These are very low-opacity layered shadows. — [vercel.com CSS](https://vercel.com)
- **Motion:**
  - Overlay: duration `.3s`, scale-in from `.96`, curve `swift cubic-bezier(.175,.885,.32,1.1)` (a slight overshoot).
  - Popover: `.2s`.
  - Hover: `color .15s`, `background .15s ease-out`.
  - Drawer-style: `transform .5s cubic-bezier(.32,.72,0,1)`.
  - — [vercel.com CSS](https://vercel.com)

#### Stripe (marketing site, "hds" design tokens)
- **Fonts:** `--hds-font-family: "sohne-var","SF Pro Display"` (Söhne variable), with Source Code Pro for code. Weights are light: `normal 300/400` and `bold 400/500`. — [stripe.com CSS](https://stripe.com)
- **Colours:**
  - Brand: `brand-600 #533afd` (indigo-violet).
  - Neutrals, which are blue-tinted rather than pure grey: `neutral-0 #fff`, `25 #f8fafd`, `50 #e5edf5`, `100 #d4dee9`, `400 #7d8ba4`, `500 #64748d`, `600 #50617a`, `700 #3c4f69`, `800 #273951`, `990 #061b31` (ink).
  - Text tokens: `solid`, `soft (600)`, `subdued (500)`, `quiet (400)`.
  - — [stripe.com CSS](https://stripe.com)
- **Tracking and radius:** `letter-spacing: -.01em` (66x) and `-.02em` (44x) dominate. The most common radius is 4px (16x), with 5px, 10px and 16px also used. — [stripe.com CSS](https://stripe.com)
- **Motion:** The dominant easing is `cubic-bezier(.25,1,.5,1)` (ease-out-quart-ish, 44x). Focus outlines animate at `.3s`. — [stripe.com CSS](https://stripe.com)

#### Notion (marketing site)
- **Fonts:** The sans is the system stack (`system-ui, ui-sans-serif, -apple-system…`). The serif is `lyon-text, georgia`. — [notion.com CSS](https://www.notion.com)
- **Warm neutrals:** `#faf9f5`, `#f1f1ef`, `#f0eee6`, `#e3e2e0`, `#dedbd2`, `#acaba9`, and ink `#32302c`. — [notion.com CSS](https://www.notion.com)
- **Tracking and radius:** Headline tracking is very tight (`-.125rem` = -2px, and `-.09375rem`). Radii are 8, 10 and 20px. — [notion.com CSS](https://www.notion.com)
- **Motion tokens ("tatami"):** fade-in 150ms, fade-out 200ms, transform 300ms. Some opacity transitions run at 80ms. — [notion.com CSS](https://www.notion.com)

#### Claude.ai / claude.com (Anthropic)
- **Fonts:** Custom `anthropicSans`, `anthropicSerif` and `anthropicMono`. — [claude.com CSS](https://claude.com)
- **Warm "ivory/clay" grey ramp (21 steps):**
  - Light end: `000 #fff`, `050 #faf9f5`, `100 #f5f4ed`, `150 #f0eee6`, `200 #e8e6dc`, `250 #dedcd1`, `300 #d1cfc5`, `400 #b0aea5`.
  - Mid: `500 #87867f`, `600 #5e5d59`, `700 #3d3d3a`.
  - Dark end: `800 #262624`, `850 #1f1e1d`, `900 #1a1918`, `950 #141413`.
  - — [claude.com CSS](https://claude.com)
- **Accent and secondary colours:**
  - Accent "clay" is `#d97757` (hover `#c6613f`, dark `#c46849`). Error is `#bf4d43`.
  - Muted secondaries: sky `#6a9bcc`, plum `#827dbd`, mineral `#629987`, cactus `#bcd1ca`, peach `#ebc9b7`, heather `#cbcadb`.
  - — [claude.com CSS](https://claude.com)
- **Measure tokens:** `text-width-body 60ch`, `headline 30ch`, `title 45ch`, `prose 80ch`, `narrow 20ch`. Max widths are `main 90rem`, `medium 74.5rem`, `small 60rem`, `narrow 41.25rem (660px)`. — [claude.com CSS](https://claude.com)
- **Container and borders:** Container margin is `clamp(2rem, …, 4rem)`. Border widths come in four steps: `.5 / 1 / 1.5 / 2px`. — [claude.com CSS](https://claude.com)
- **Easing:** `ease-out-power2 (.25,1,.5,1)` and `ease-out-expo (.19,1,.22,1)`, among others. — [claude.com CSS](https://claude.com)
- **Third-party teardowns:**
  - Page backgrounds reported: `#faf9f5`, `#f8f8f6`, `#f0efea`.
  - Accent reported as `#cc785c` or `#cd6f47`.
  - Primary CTAs described as black pills.
  - These are approximations from the marketing site, and the claude.com CSS above supersedes them.
  - — [webdesignhot design.md](https://www.webdesignhot.com/design.md/claude-ai/); [shadcn.io claude](https://www.shadcn.io/design/claude/raw)

#### ChatGPT (chatgpt.com app CSS)
- **Fonts:** System UI font (`ui-sans-serif, -apple-system, system-ui, "Segoe UI", Helvetica…`). — [chatgpt.com CSS](https://chatgpt.com)
- **Spacing and widths:** `--spacing: 4px` (Tailwind base). `--thread-content-max-width` is `40rem` / `42rem` / `48rem`, with `60rem` at wider breakpoints. That gives a 640-768px reading column. — [chatgpt.com CSS](https://chatgpt.com)
- **Toolbar and radii:** Toolbar height is `46px` (also `calc(4px*13)` = 52px, `toolbar-sm 36px`, `toolbar-pane 40px`). The composer radius is `calc(4px*5.5)` = 22px or `radius-4xl`. `radius-lg-base` is `.5rem`/`.625rem` (8-10px). — [chatgpt.com CSS](https://chatgpt.com)
- **Colours:**
  - Text: `#1a1c1f` (light) and `#f2f2f2`/`#f7f7f7` (dark). Secondary text is foreground at 65% via `color-mix`.
  - Borders are alpha black: `color-border-light #0000000d`, `border #0000001a`, `border-heavy #00000026`.
  - Surfaces: `secondary #e8e8e8`, `tertiary #f3f3f3`, surface `#fff`.
  - — [chatgpt.com CSS](https://chatgpt.com)

#### Perplexity
- **Fonts:** Custom `pplxSans`, `pplxSerif` and `pplxSerifNarrow`, with a serif used for answers (`--font-serif-answer-letter-spacing: 0em`). — [perplexity.ai CSS](https://www.perplexity.ai)
- **Colour:** Mostly alpha white/black (`#ffffff1a`, `#ffffff0d`, `#0000000d`). — [perplexity.ai CSS](https://www.perplexity.ai)
- **Sizes and radii:** The most common sizes are `.875rem` (14px) and 1rem. Radii run 4, 5, 12, 28 and 32px (large pills for the search box). — [perplexity.ai CSS](https://www.perplexity.ai)
- **Easing:** `cubic-bezier(.4,0,.2,1)` (Tailwind default, 61x) and `(.16,1,.3,1)` (33x). — [perplexity.ai CSS](https://www.perplexity.ai)

#### Granola
- **Fonts:** Body is `"KMR Melange Grotesk"`. Display is `"Quadrant Notepad"`, a serif-ish display face. — [granola.ai CSS](https://www.granola.ai)
- **Colour:** A chartreuse accent `#d1e043`. Everything else is alpha black/white (`#0000000d`, `#0000001a`). — [granola.ai CSS](https://www.granola.ai)
- **Radius:** Pills (9999px, 12x) and 12px cards (11x). — [granola.ai CSS](https://www.granola.ai)
- **Easing:** `(.16,1,.3,1)` (expo-out). — [granola.ai CSS](https://www.granola.ai)

#### Superhuman
- **Fonts:** Custom `"Super Sans VF"` and `"Super Serif VF"` (variable). — [superhuman.com CSS](https://superhuman.com)
- **Tracking:** Tight: `-1.28px` and `-.0225em` on headings, `-.14px` / `-.16px` on small text. — [superhuman.com CSS](https://superhuman.com)
- **Motion:** `transition: translate .3s ease-in-out`. A `--motion-duration-base` token exists. — [superhuman.com CSS](https://superhuman.com)

#### Raycast
- **Fonts:** Inter for UI, Geist Mono and JetBrains Mono for code, and Instrument Serif for display accents. — [raycast.com CSS](https://www.raycast.com)
- **Dark-first colour:** Text uses alpha whites (`#fff`, `#fff9` = 60%, `#fff6` = 40%, `#ffffffe6` = 90%). Accents are red `#ff6363` and blue `#56c2ff`. — [raycast.com CSS](https://www.raycast.com)
- **Sizes and tracking:** 14px (83x), 13 (48x), 12 (43x). Small text uses *positive* tracking `.2px` (67x) on a dark background. — [raycast.com CSS](https://www.raycast.com)
- **Radii:** 4 (31x), 6 (27x), 8, 10, 12 and 18px. — [raycast.com CSS](https://www.raycast.com)
- **Motion:** Transitions are mostly `.3s`, with easing `(.23,1,.32,1)` (quint-out). — [raycast.com CSS](https://www.raycast.com)

#### Attio
- **Fonts:** Inter for UI, Inter Display for headings, Tiempos Text serif (17 uses on the marketing site) and JetBrains Mono. — [attio.com CSS](https://attio.com)
- **Colour:** Cool greys `#eeeff1` and `#e6e7ea`, blue accent `#245bc2`, tint `#e5eeff`. — [attio.com CSS](https://attio.com)
- **Sizes and tracking:** The most frequent sizes are 13, 12, 11, 16 and 14px, with 56px heroes. Tracking is `-.015em` (17x), `-.01em` and `-.02em`. — [attio.com CSS](https://attio.com)
- **Radii:** 5, 6, 7, 8 and 9px, plus pills. — [attio.com CSS](https://attio.com)
- **Easing:** `(.65,0,.35,1)`, `(.23,1,.32,1)` and `(.33,1,.68,1)`. — [attio.com CSS](https://attio.com)

#### Cal.com (marketing site)
- **Fonts:** Cal Sans for both `--font-sans` and `--font-display`. — [cal.com CSS](https://cal.com)
- **Colour:** Ink `#242424` / `#111`, navy `#0f234b` (also as 7% alpha `#0f234b12` for borders). — [cal.com CSS](https://cal.com)
- **Radii:** 8, 12, 20, 22 and 24px. — [cal.com CSS](https://cal.com)
- **Sizes:** Many small labels (10, 11, 13, 15px). Display sizes are 30, 32, 40 and 44px. — [cal.com CSS](https://cal.com)
- **Motion:** UI transitions are short (`.12s` / `.15s` / `.2s ease-in`). The signature easing is `(.22,1,.36,1)` (21x). — [cal.com CSS](https://cal.com)

### Inferences
- **The typical stack:**
  - A grotesk/neo-grotesk sans (Inter, Geist, Söhne, a custom sans) for UI.
  - A serif (Tiempos, Lyon, Copernicus/anthropicSerif, Super Serif, pplxSerif, Instrument Serif, Quadrant) used selectively for display or for long-form answers. 8 of the 13 products load a serif.
  - A mono for code and metadata.
- **Grey systems split into two camps:**
  - Pure-neutral or cool: Vercel (0% saturation), Linear (very slightly cool), Stripe (blue-tinted), Attio (cool).
  - Warm paper: Claude (`#faf9f5`/`#f5f4ed`/`#141413`), Notion (`#faf9f5`/`#f0eee6`/`#32302c`).
  - Warm paper reads as "calm, literary, human". Cool neutral reads as "precise, tool-like".
- **Alpha greys:** Nearly every product defines borders and secondary text as *alpha* black or white (5-15% for borders, 40-65% for secondary text), not as fixed hex values. This keeps surfaces coherent on any background.
- **Accent use:** One saturated accent per product (Linear `#5e6ad2`/`#7170ff`, Stripe `#533afd`, Claude `#d97757`, Vercel `#0090ff`, Granola `#d1e043`, Attio `#245bc2`). Status colours are kept separate.
- **App-shell numbers:**
  - Sidebar 232-280px (Linear).
  - Top bar 46-52px (ChatGPT) or translucent with blur (Linear).
  - Chat reading column 640-768px (ChatGPT 40-48rem; Claude 60ch body / 41.25rem narrow).
  - Marketing container 1200px (Vercel) to 1440px (Claude, 90rem).

### Gaps
- **Not inspected directly:**
  - The logged-in app CSS for Claude.ai, which sits behind Cloudflare or a login. The homepage returned a 5KB challenge page.
  - Notion's in-app CSS (sidebar width, `#37352f` text).
  - Superhuman's in-app CSS.
  - Attio's app.
  - Cal.com's app tailwind preset (the GitHub path returned 404 and code search returned nothing).
- **Not covered:** Arc/Dia (no fetch done). This is a gap.
- **Unverified memory:** Commonly cited values from memory (Notion sidebar about 240px and text `#37352f`; Claude.ai chat column about 768px) are unverified here.
- **Unreliable cross-site comparison:** Exact button heights are only confirmed for Linear (24/32/40/44). Vercel's Geist docs list sizes small/medium/large, but the pixel values were not extracted.

## Q2. 2025-2026 gallery trends for SaaS/AI landing pages and app UIs

### Takeaway
The hero has settled into a standard form: a short headline, one supporting sentence, one or two CTAs, and a real product screenshot or interactive demo. Below it come a logo band, then bento-grid feature modules. Bold or editorial serif headlines, warm or muted palettes and purposeful micro-motion are the named 2026 trends. Most trend articles come from agencies or vendors, and their adoption statistics are untraceable.

### Cited findings
- **Hero structure:** A SaaSFrame analysis of hundreds of landing pages (297 in its SaaS category, as of Nov 2026) says the typical hero is a short headline, one supporting sentence, one or two buttons and a picture of the product. — [SaaSFrame 2026 trends](https://www.saasframe.io/md/blog/10-saas-landing-page-trends-for-2026-with-real-examples)
- **SaaSFrame's 10 trends for 2026:**
  1. Story-driven heroes (Notion, Linear, Framer).
  2. Personalised, benefit-led CTAs (Figma).
  3. Purposeful micro-animations that demonstrate the feature (Peec AI).
  4. Immersive product previews or interactive demos (Amplitude, Zendesk via Guideflow).
  5. AI-assisted visuals.
  6. Split-screen layouts.
  7. Real UI instead of abstract illustration (Coherence).
  8. Conversion navigation with fewer links and a persistent primary CTA.
  9. Modular layouts with bento grids and logo rows.
  10. Bold serif headlines and expressive palettes.

  — [SaaSFrame](https://www.saasframe.io/md/blog/10-saas-landing-page-trends-for-2026-with-real-examples)
- **Bento adoption:** "67% of top 100 ProductHunt SaaS use bento grids" is repeated across vendor blogs but could not be traced to a dataset. One B2B article argues bento suits multi-product suites (Notion, Linear) and is the wrong default for single-product tools. — [pravinkumar.co bento](https://www.pravinkumar.co/blog/bento-grids-b2b-saas-homepage-design-trend-2026); [SaaSHero trends](https://www.saashero.net/design/top-landing-page-design-trends/)
- **Other claims:** Some vendor sources say dark mode plus glassmorphism is "standard" for high-performing 2026 SaaS pages. This is promotional and unverified. — [SaaSHero](https://www.saashero.net/design/landing-page-design-inspiration-2026/)
- **Serif-display evidence from live CSS:**
  - Linear loads Tiempos Headline.
  - Attio uses Tiempos Text heavily.
  - Raycast uses Instrument Serif.
  - Granola uses Quadrant.
  - Superhuman uses Super Serif.
  - Perplexity uses pplxSerif.
  - Claude uses anthropicSerif.
  - Notion uses Lyon.
  - — [linear.app](https://linear.app), [attio.com](https://attio.com), [raycast.com](https://www.raycast.com), [granola.ai](https://www.granola.ai), [superhuman.com](https://superhuman.com), [perplexity.ai](https://www.perplexity.ai), [claude.com](https://claude.com), [notion.com](https://www.notion.com) CSS

### Inferences
- **Serif-display plus sans-body is now mainstream among premium AI and productivity brands.** It is not just a gallery trend: 8 of the 13 products studied load a serif.
- **Muted palettes dominate.**
  - The alpha-heavy colour usage (Granola, Perplexity and Raycast are almost entirely `#fff`/`#000` with alpha) is consistent with the trend.
  - Accent colour is reserved for a single CTA or highlight.

### Gaps
- Mobbin, Refero, Godly, Awwwards and Land-book were not fetched (galleries are image-based or need a login). There are no quantitative counts from them.
- The trend claims rest on SaaSFrame plus agency blogs.

## Q3. What makes a design feel "premium/calm" vs "cheap/busy"

### Takeaway
The measurable signals in these systems are:
- A restricted neutral ramp with one accent.
- Low-contrast hairline borders (5-10% alpha).
- Extremely soft, layered shadows (2-6% opacity).
- A small, consistent radius set.
- Tight display tracking with comfortable body line-height (1.4-1.5).
- 12-14px dense UI text.
- Short ease-out motion.

"Cheap" usually means the reverse: many hues, heavy shadows, mixed radii, default tracking on large type, and long or bouncy animation.

### Cited findings
- Linear deliberately reduced the amount of colour (chrome/blue) in its themes for a "more neutral and timeless appearance". It reduced visual noise in the sidebar, tabs and headers, and it aligned labels, icons and buttons. — [Linear redesign](https://linear.app/now/how-we-redesigned-the-linear-ui)
- Vercel elevation uses opacities of `#00000005` to `#0000000f`, which is 2-6%. — [vercel.com CSS](https://vercel.com)
- Borders as alpha values:
  - ChatGPT: `#0000000d` / `#0000001a` / `#00000026`.
  - Linear: `#0000000d` / `#00000014` (translucent).
  - Vercel: `#00000014`.
  - — [chatgpt.com](https://chatgpt.com), [linear.app](https://linear.app), [vercel.com](https://vercel.com) CSS
- Display-type tracking:
  - Geist uses -6% of the font size at 40px and above and -2% at small sizes.
  - Stripe uses -1% to -2%.
  - Notion headlines use -2px.
  - Body text stays near 0 (Linear -.003em).
  - — [vercel.com](https://vercel.com), [stripe.com](https://stripe.com), [notion.com](https://www.notion.com) CSS
- Light font weights for a premium feel: Stripe normal weight is 300/400 and "bold" is only 400/500. Linear uses medium 510 and semibold 590. Vercel marketing headings use 450. — [stripe.com](https://stripe.com), [linear.app](https://linear.app), [vercel.com](https://vercel.com) CSS
- Contrast for accessibility: Linear exposes a contrast variable, and Vercel provides a 10-step ramp in oklch/lab for perceptual consistency. — [Linear redesign](https://linear.app/now/how-we-redesigned-the-linear-ui); [vercel.com CSS](https://vercel.com)
- Restricted navigation and a single persistent primary CTA are a named conversion trend. — [SaaSFrame](https://www.saasframe.io/md/blog/10-saas-landing-page-trends-for-2026-with-real-examples)

### Inferences
- **Recipe for "calm":**
  - Base unit and radius: a 4px base unit, 3-4 radius values (for example 6 for controls, 12 for cards, 9999 for the main CTA), and the same radius on every control.
  - Colour: one accent at most for the primary action per view. Greys do everything else.
  - Borders and depth: 1px or 0.5px borders at 6-10% alpha instead of heavy shadows.
  - Type: body 15-16px with line-height 1.5 (24px). UI 13-14px with line-height 20px. Display text at -2% to -4% tracking with line-height 1.0-1.2.
  - Measure: about 60-75ch.
- **Warm off-white backgrounds** (`#faf9f5`, `#f5f4ed`) plus warm near-black ink (`#141413`, `#32302c`) are what make Claude and Notion feel "human". They avoid the clinical feel of `#fff` on `#000`.

### Gaps
- No empirical study was found that quantifies whitespace ratios or links "premium" perception to specific values. The recipe above is inferred from convergent practice.

## Q4. Empty states, loading/skeletons, micro-interactions

### Takeaway
From the CSS, micro-interactions in these products are short and restrained. Hover and colour changes take 80-160ms. Popovers and fades take 150-200ms. Overlays and modals take 300ms, often scaling from 0.96. Larger choreography takes 0.5-0.7s and is used only in marketing. The curves are ease-out (quad, quart, expo, quint), with only slight overshoot.

### Cited findings
- Linear: hover colour changes take `.15s`/`.16s` with ease-out-quad. `--speed-highlightFadeOut: .15s`. — [linear.app CSS](https://linear.app)
- Vercel: popover `.2s`; overlay `.3s` scaling from `.96` with `cubic-bezier(.175,.885,.32,1.1)`; colour changes `.15s`. — [vercel.com CSS](https://vercel.com)
- Notion: fade-in 150ms, fade-out 200ms, transform 300ms, and some opacity changes at 80ms. — [notion.com CSS](https://www.notion.com)
- Cal.com: menus open with `opacity .12s` + `transform .12s`, or `.15s/.2s ease-in`. Marketing motion uses `(.22,1,.36,1)` and `(.2,.8,.2,1)` at `.5s`. — [cal.com CSS](https://cal.com)
- Perplexity: `transform .18s ease-out` + `opacity .18s`, and `.15s` opacity. — [perplexity.ai CSS](https://www.perplexity.ai)
- Attio marketing reveals: `opacity .7s cubic-bezier(.37,0,.63,1)`, and `transform .5s ease-out` combined with filter (blur-in). — [attio.com CSS](https://attio.com)
- Raycast: transitions are mostly `.3s` with quint-out `(.23,1,.32,1)`. — [raycast.com CSS](https://www.raycast.com)
- SaaSFrame lists "purposeful micro-animations" that demonstrate the feature, not decoration. — [SaaSFrame](https://www.saasframe.io/md/blog/10-saas-landing-page-trends-for-2026-with-real-examples)

### Inferences
- **Suggested motion tokens:**

  | Use | Duration | Curve |
  |---|---|---|
  | Hover/colour | 150ms | ease-out |
  | Menus/popovers | 150-200ms, opacity + 4-8px translate or scale .96 to 1 | (.16,1,.3,1) or (.25,1,.5,1) |
  | Modals/sheets | 300ms | as above |
  | Exits | roughly 20-30% faster than entrances (Notion fades in at 150ms and out at 200ms; Vercel uses swift overshoot only on overlays) | — |

- Honour `prefers-reduced-motion`. Several bundles define `transition: none` overrides.

### Gaps
- Empty-state and skeleton design (copy, illustration style, shimmer vs pulse) cannot be seen in CSS, and the logged-in apps were not browsed. No cited data was gathered on the empty states of Linear, Notion, Claude or ChatGPT. This needs screenshots from Mobbin or the apps themselves.
