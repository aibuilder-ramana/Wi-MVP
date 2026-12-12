# JoinCard

The Google Meet room of one consultation (D41). The backend decides the state; the card only draws it. It appears under the twin's Meet message in the chat, in the consultation page's footer, and is the rule behind the next card's Join action.

- **`not_yet`**: a disabled secondary button **Join Google Meet** with a countdown hint: *"Opens in 3 days"* → *"Opens in 23 hours"* → *"Opens in 59 minutes"* (days from 24 h, hours from 1 h, then minutes, never below 1). A countdown has no time zone, so the user and the expert never see different hours; it refreshes every 10 s. The room opens 10 minutes before the start.
- **`open`**: the primary button **Join Google Meet**, a plain external link to the room. It stays open until 15 minutes after the end (calls run over).
- **`closed`**: *"This consultation has ended."*, no button.
- **`canceled`**: *"This consultation was canceled."*, no button. The link is never shown for a canceled consultation.

Tokens only: `Button` (primary/secondary, `size-touch` by default or `compact` inside a chat bubble), `caption` / `text-secondary` for the lines. No new colors or sizes.

The link itself is public (it is Google's, and the expert is the host); Wi only controls when it shows it. The card never carries the URL in a chat message: the front asks `GET /api/chats/{chat}/consultations/{id}/join` and uses the server's `seconds_*` to refresh at each boundary.
