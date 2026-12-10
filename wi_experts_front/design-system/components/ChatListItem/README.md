# ChatListItem

One row of the chat list, like WhatsApp. The whole row is a button of at least 44px.

- **Avatar** 48px (`size-avatar-list`): photo, initials (see Avatar), or the Wi logo for the agent chat.
- **Line 1:** name in `label` / `ink`, cut with "…". For an expert's chats where the expert is the one asking, a small **You asked** tag (`tag`, `text-chip` on `tint-blue`) sits next to the name.
- **Line 2:** if the last message is mine, its Ticks first; then the last message in `caption` / `text-secondary`, one line, cut with "…".
- **Right column:** the time in `meta` / `text-muted` (today `4:32 PM`, yesterday `Yesterday`, before that `3 Dec`); below it, left to right: the **twin paused** icon (`BotOff`, expert's view only), the **pin** icon, and the **unread count** (white on `unread-badge` in a pill, `99+` above 99). With unread messages the time turns `brand-blue` and semibold.
- The Wi agent row (`wi`) never shows an unread count, even if it had unread messages (decision P7): the screen passes `unread={0}`. Its time is empty (no message yet) and its line is "Ask me anything".
- **Order** (decided by the screen): pinned first, then by last message, newest on top.
- **Selection:** long-press (about 500 ms; moving more than a few px cancels it), a right-click, or the keyboard's context-menu key starts selection. In selection mode a tap toggles the row (`aria-pressed`); selected rows are `tint-selected` with a `brand-blue` tick on the avatar. The click that ends a long-press does not open the chat.
- Accessibility: the row reads as name, tags, ticks' text, last message and time; the unread count and the pin / paused icons have text alternatives ("3 unread messages", "Pinned", "AI twin paused").
- Wrap rows in a `<ul>`; the component renders the `<li>`.

- The selection tick (a `brand-blue` circle with a white check on the avatar) has **no animation**: every selected row must look the same at every moment, also right after "Select all chats" marks them all at once (E14: a fade-in made the freshly marked rows look almost empty next to the one that was already marked).

- **Action** (`action`): an optional quiet action at the bottom-right of the row ("Open" on a "Starting soon" row). It is its own button, a sibling of the row's main button (never nested), with a 44px hit area; the row gets 48px of bottom padding so it never covers the unread count. The row's own tap still does its usual action.
