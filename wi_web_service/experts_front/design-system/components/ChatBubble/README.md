# ChatBubble

Chat messages. **Mine** is on the right in `chat-bubble-mine` (a very soft blue tint) with `chat-bubble-mine-ink` text (the same `ink` as theirs); **theirs** is on the left in `chat-bubble-theirs` (white) with a 1px `border-subtle`. Both `radius-sm`, 10px × 14px padding, `body` text, up to 88% (mine) / 92% (theirs) wide. The chat sits on `chat-surface` (light grey).

## The expert's chat with a client (`.wi-turns`)

Put `wi-turns` on the thread. Bubbles and sides go away: every turn is on the left, with no box and a
`border-subtle` line under it; the client's words carry a 2px coral rule and a 14px indent. Who is
talking is the sender line ("AI twin"), and the coral rule for the client. The rest of this file
describes the bubbles, still used in the chat with Wi.

## Who is talking (above the bubble)

- **AI twin, in the expert's view** (`variant="twin"`): the name in `caption` semibold / `text-secondary`, an **AI twin** tag (`tag`, `ai-tint` / `ai-ink`) and nothing else (no AI icon: the tag is enough). Every twin message carries the tag in the expert's view (where twin messages are on the right). The twin bubble can carry a small `Menu` (⋮) at the end of the name line ("Correct"); only the expert sees it.
- **AI twin, in the user's view** (`variant="expert-ai"`, D23): the expert's name only, **no** tag; a small `SparkleIcon` (12px, `text-muted`, `aria-label="Answered with AI assistance"`) next to the time inside the bubble. The user sees the expert, not the twin.
- **Expert in person** (`variant="expert-human"`): the name only, **no** AI tag.
- **Wi** (`variant="wi"`): the Wi logo (16px) and **Wi** in `caption` semibold / `text-secondary`; no tag. Used for what Wi itself does outside a conversation, and for Wi's messages in the Wi row (the user's conversation with Wi, D35/D39: the user's own are plain "mine" bubbles without ticks). Wi's buttons (the same ones it sends on WhatsApp) go in the footer as compact secondary Buttons; tapping one sends its id, shows its title as the user's message and removes that message's buttons. While Wi's answer is on its way, a `thinking` Wi bubble. Not for booking: a booking that is back-and-forth messages inside the chat ("let me find a time…" and the three slots) is signed like the twin's replies (`expert-ai` on the user's side, `twin` on the expert's), even with the twin paused (Martin, 2026-12-11; replaces 2026-12-07). If booking later moves to its own cards with a different interaction, those cards are Wi's.
- **Default** (the onboarding twin preview): a 20px Avatar (**sm**), the name and an **AI** tag (`tag`, `ai-tint` / `ai-ink`) outside the bubble. Unchanged.

## Inside the bubble

- **Time and ticks** at the bottom right (`meta`): `chat-bubble-mine-meta` (4.9:1) in mine, `text-muted` in theirs, then the Ticks of my message (only mine). In `expert-ai`, the 12px `SparkleIcon` sits between the time and the ticks.
- **Thinking** (`thinking`): the twin's bubble shows a spinner (TypingIndicator) instead of text, under the usual sender line. The reply then replaces it, complete.
- **Footer** (`footer`): a button or buttons under the text, such as **Book a consultation** or the three time slots of the simulated booking.
- A "mine" bubble can be a button (a question to tap), introduced by one line above in `label` / `ink`.
- Message text can be simple Markdown (bold, lists, links), rendered by the screen.

## Which side

- User's view: my messages right/blue tint; the twin (`expert-ai`: name + sparkle by the time) and the expert left/white.
- Expert's view: my messages, the twin's and the expert's, **right/blue tint** (told apart by the "AI twin" tag: name + tag above the bubble, **aligned to the right** like the bubble); the user's, left/white, with no name (the header has it). Ticks on the right-hand messages are the user's read state: grey until the user opens the chat, then blue. The twin's bubble has no "Book a consultation" button there (it is for the user).

## Error line and retry (E14)

- **Error** (`error`): a line under the text in `caption` semibold / `warning-ink`. Used on a message of mine that did not go out: "Not sent. Tap to retry", with the bubble as a button (`onClick`). While it waits for the network it shows the clock (`Ticks` "sending") instead.
- A twin message that failed shows the server's text ("Sorry — I couldn't answer that just now.") as a normal bubble, without the spinner.
- The twin's text is drawn by **ChatMarkdown**; mine and the expert's are plain text with their line breaks.
- The "Book a consultation" button goes in `footer` (Button, secondary, compact) and opens the Consultations sheet. The three proposed times of a booking go in `footer` too, as **SlotOptions**, inside the twin's bubble (`expert-ai` / `twin`).
