# ChatScreen

The frame of one chat: the **ChatHeader** on top, the **ConnectionBanner** under it (only while the connection is down), the **MessageList** filling the middle and the **Composer** at the bottom. Phone width (`size-screen`, never wider than the viewport), as tall as the visible screen (`h-dvh`), `chat-surface` behind. No footer (TabBar): chat screens leave the tab bar out.

- The Wi row (the user's conversation with Wi, D35/D39) is a chat like the others: the Composer writes to Wi.
- When the chat can't be shown (loading, "This chat isn't available.", a load error) the middle holds a centred message and the header is the `ChatHeaderSkeleton` (back arrow and grey placeholders), so the back arrow always works.
- `viewport.interactiveWidget = "resizes-content"` makes the on-screen keyboard shrink the page on Chrome for Android, so the Composer stays above it.
