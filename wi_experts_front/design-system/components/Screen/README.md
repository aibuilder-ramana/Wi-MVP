# Screen

The frame of every web screen: mobile first at 390px, with a header, one scrolling content area, a sticky footer and
an optional bottom tab bar. `ScreenTitle` is the one `h1` of the screen plus its intro line.

- Props: `header`, `footer`, `nav`, `flush`, `children`. `footer` holds the main button and at most one quiet link;
  `nav` is the `TabBar` on the tab screens (chat, expert profile and login have none).
- `flush`: edge-to-edge content with no padding and no gap, for full-width lists (the chat list). The normal content
  uses `space-5` padding and `space-5` between sections.
- Layout tokens: `surface-page`, `max-w-screen-mobile` (390px), `space-5`, `shadow-footer`, `border-subtle`. The
  frame never grows wider than the phone: on a 375px screen it shows whole, nothing is cut.
- One `ScreenTitle` per screen, at the top of the content. Do not add a second `h1`; cards and sections use `h2` /
  `h3`. The header label is not the page title (the `ScreenHeader` rule).
