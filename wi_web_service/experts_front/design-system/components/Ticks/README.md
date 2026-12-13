# Ticks

Delivery ticks on **my** message, like WhatsApp. Colour is never the only signal: the number of ticks changes too, and each state has a text alternative (`role="img"` + `aria-label`).

| State | Look | Token | Text alternative |
|---|---|---|---|
| Sending (offline, queued) | clock | `tick-sent` | Sending |
| Sent (the server has it) | 1 tick | `tick-sent` | Sent |
| Delivered (the other side is connected) | 2 ticks | `tick-sent` | Delivered |
| Read by the AI twin | 2 ticks, green | `tick-read-ai` | Read by the AI twin |
| Read by a person | 2 ticks, blue | `tick-read-human` | Read |

- 16px Lucide icons (`Check`, `CheckCheck`, `Clock`), 2px stroke.
- **One token set** (since 2026-12-07 my bubble is a soft blue tint, not brand-blue): every tick passes 3:1 on white, on `chat-bubble-mine` and on `chat-surface`. `tick-sent` 5.4 / 4.4 / 4.7:1, `tick-read-ai` 4.4 / 3.6 / 3.9:1, `tick-read-human` 5.8 / 4.8 / 5.1:1.
- Where: bottom right inside my bubble next to the time (ChatBubble does it with `time` + `ticks`), and in front of the last-message line in a ChatListItem when the last message is mine.
- Green and blue can change later: always use the tokens.
