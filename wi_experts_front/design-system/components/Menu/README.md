# Menu

The ⋮ drop-down. A 44px round icon button opens a short list of actions under it, aligned to its right edge.

- **No items, no menu:** the ⋮ button is not rendered at all. No empty menus, no "Nothing here yet".
- Panel: `surface-card`, 1px `border-subtle`, `radius-xl`, `shadow-card`, at least 224px wide. Items are `body` / `ink`, 44px tall, with an optional 20px `brand-blue` icon.
- **At most 6 items.** Never the screen's main action and never a state (a switch, a status): the menu is only for secondary actions.
- **Destructive action** (`tone="danger"`): red text (`danger-text`) and icon, always last, after a `border-subtle` separator. Beyond the destructive one, items keep their order.
- Chat header (user): **Expert profile** and **Consultations**.
- Accessibility: the button has an `aria-label`, `aria-haspopup`, `aria-expanded`, `aria-controls`; the panel is `role="menu"` with `role="menuitem"` buttons and a `role="separator"` before the destructive group. Opening moves focus to the first item; Arrow keys, Home and End move; **Escape** closes and returns focus to the button; Tab or a click/tap outside closes; choosing an item closes it.

- **Disabled item** (`disabled`): shown muted in `disabled-ink`, `aria-disabled`, still reachable with the arrow keys, does nothing and keeps the menu open.
