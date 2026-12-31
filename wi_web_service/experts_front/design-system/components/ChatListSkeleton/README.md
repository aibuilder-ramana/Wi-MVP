# ChatListSkeleton

What the chat list shows while its first load is in flight: six grey rows with the shape of a `ChatListItem` (48px avatar square (`wi-avatar`), a name line, a message line and a short time), pulsing slowly.

- Colour: `border-subtle` bars on `surface-card` rows, 1px `border-subtle` between rows. Bars are `radius-pill`.
- Motion: a soft pulse (Tailwind `animate-pulse`); it stops under `prefers-reduced-motion`.
- Accessibility: one `role="status"` with the label "Loading chats"; the grey rows are hidden from screen readers.
- Only for the first load. A reload with a list already on screen keeps the list.
