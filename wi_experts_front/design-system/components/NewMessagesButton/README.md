# NewMessagesButton

"↓ New messages": a pill that floats 12px above the bottom of the MessageList, centred, when a message arrives while the reader is looking at older ones.

- `brand-blue` fill, white `action-text`, `ChevronDown` icon (18px), `rounded-pill`, `shadow-card`, 44px tall. It pops in (`wiPop`).
- Tapping it scrolls to the newest message and hides it; scrolling to the bottom by hand hides it too. It never appears for the user's own messages (they always scroll down).
