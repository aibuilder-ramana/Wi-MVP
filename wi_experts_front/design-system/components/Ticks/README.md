# Ticks

Delivery ticks on **my** message, like WhatsApp. Colour is never the only signal: the number of ticks changes too, and each state has a text alternative (`role="img"` + `aria-label`).

| State | Look | Token (light surface / inside my bubble) | Text alternative |
|---|---|---|---|
| Sending (offline, queued) | clock | `tick-sent` / `tick-sent-on-mine` | Sending |
| Sent (the server has it) | 1 tick | `tick-sent` / `tick-sent-on-mine` | Sent |
| Delivered (the other side is connected) | 2 ticks | `tick-sent` / `tick-sent-on-mine` | Delivered |
| Read by the AI twin | 2 ticks, green | `tick-read-ai` / `tick-read-ai-on-mine` | Read by the AI twin |
| Read by a person | 2 ticks, blue | `tick-read-human` / `tick-read-human-on-mine` | Read |

- 16px Lucide icons (`Check`, `CheckCheck`, `Clock`), 2px stroke.
- **Two token sets**, because one colour can't pass 3:1 on both a white surface and the blue bubble. Light surface (chat list row, white bubble): `tick-sent` (5.4:1 on white), `tick-read-ai` (4.4:1), `tick-read-human` (5.8:1). Inside my `chat-bubble-mine` bubble pass `onMine`: `tick-sent-on-mine` (4.5:1), `tick-read-ai-on-mine` (3.9:1), `tick-read-human-on-mine` (3.9:1). `brand-blue` would vanish on the blue bubble, so the human tick is a light cyan there.
- Where: bottom right inside my bubble next to the time (ChatBubble does it with `time` + `ticks`), and in front of the last-message line in a ChatListItem when the last message is mine.
- Green and blue can change later: always use the tokens.
