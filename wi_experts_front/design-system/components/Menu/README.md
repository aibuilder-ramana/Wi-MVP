# Menu

The ⋮ drop-down. A 44px round icon button opens a short list of actions under it, aligned to its right edge.

- Panel: `surface-card`, 1px `border-subtle`, `radius-xl`, `shadow-card`, at least 224px wide. Items are `body` / `ink`, 44px tall, with an optional 20px `brand-blue` icon.
- Empty menu: shows "Nothing here yet" in `body` / `text-secondary` (the chat list's menu is empty for now; the options come later).
- Chat header (user): **Expert profile** and **Consultations**.
- Accessibility: the button has an `aria-label`, `aria-haspopup`, `aria-expanded`, `aria-controls`; the panel is `role="menu"` with `role="menuitem"` buttons. Opening moves focus to the first item; Arrow keys, Home and End move; **Escape** closes and returns focus to the button; Tab or a click/tap outside closes; choosing an item closes it.

- **Disabled item** (`disabled`): shown muted in `disabled-ink`, `aria-disabled`, still reachable with the arrow keys, does nothing and keeps the menu open. Used for "Consultations" until the sheet exists (E16).
