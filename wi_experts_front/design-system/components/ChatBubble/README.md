# ChatBubble

Chat messages, as in the AI twin preview.

- **Mine** (the person asking): `brand-blue` fill, white `body` text, on the right, up to 88% wide. Can be a button: a list of questions to tap, introduced by one line above them in `label` / `ink` ("Tap any of these questions"), not by a hint inside each bubble.
- **Theirs** (the AI twin): white (`surface-card`), 1px `border-subtle`, `ink` `body` text, on the left, up to 92% wide.
- Both `radius-sm`, 10px × 14px padding.
- **The sender goes outside the bubble, above it on the left**: a 20px Avatar (**sm**), the name in `caption` semibold / `text-secondary` ("Arjun's AI twin") and an **AI** tag (`tag`, `ai-tint` / `ai-ink`). The bubble holds only the message.
- AI is always labelled: every twin message carries the AI tag.
