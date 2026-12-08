# MessageList

The scrolling area of a chat. Background `chat-surface` (light grey); bubbles stacked 8px apart with 12px of padding; short threads sit at the bottom, like WhatsApp. It is `role="log"` with `aria-live="polite"`, so new messages are announced.

- **Scroll behaviour** (the screen's hook, `use-thread-scroll.ts`): it opens at the bottom; a new message keeps you at the bottom if you were there (also when a bubble grows, e.g. the spinner turning into text); a message of yours always takes you down; if you are reading older messages a new one does not move you and the **NewMessagesButton** appears.
- **Older messages:** near the top the screen asks for the previous page; a 24px strip above the first bubble shows a spinner while it loads, and the view stays on the message you were reading.
- The `floating` slot holds the NewMessagesButton, centred 12px above the bottom edge.
