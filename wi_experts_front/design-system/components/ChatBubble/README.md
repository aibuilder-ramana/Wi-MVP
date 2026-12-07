# ChatBubble

Chat messages. **Mine** is on the right in `chat-bubble-mine` (`brand-blue`) with `chat-bubble-mine-ink` text; **theirs** is on the left in `chat-bubble-theirs` (white) with a 1px `border-subtle`. Both `radius-sm`, 10px × 14px padding, `body` text, up to 88% (mine) / 92% (theirs) wide. The chat sits on `chat-surface`.

## Who is talking (above the bubble)

- **AI twin** (`variant="twin"`): the name in `caption` semibold / `text-secondary`, an **AI twin** tag (`tag`, `ai-tint` / `ai-ink`) and, on the far right of that line, the **AI mark** (sparkles icon, 16px, `ai-ink`). Every twin message carries the tag. The same in the expert's view (where twin messages are on the right).
- **Expert in person** (`variant="expert-human"`): the name only, **no** AI tag and no mark.
- **Default** (the onboarding twin preview): a 20px Avatar (**sm**), the name and an **AI** tag (`tag`, `ai-tint` / `ai-ink`) outside the bubble. Unchanged.

## Inside the bubble

- **Time and ticks** at the bottom right (`meta`): `chat-bubble-mine-meta` (4.7:1) in mine, `text-muted` in theirs, then the Ticks of my message (only mine).
- **Thinking** (`thinking`): the twin's bubble shows a spinner (TypingIndicator) instead of text, under the usual sender line. The reply then replaces it, complete.
- **Footer** (`footer`): a button or buttons under the text, such as **Book a consultation** or the three time slots of the simulated booking.
- A "mine" bubble can be a button (a question to tap), introduced by one line above in `label` / `ink`.
- Message text can be simple Markdown (bold, lists, links), rendered by the screen.

## Which side

- User's view: my messages right/blue; twin and expert left/white.
- Expert's view: my messages, the twin's and the expert's, **right/blue** (both marked as above); the user's, left/white. Ticks on the right-hand messages are the user's read state.
