# ChatHeader

The top of a chat, like WhatsApp or Telegram. White (`surface-card`) with a `border-subtle` bottom hairline, at least 64px tall. Left to right: **Back** (44px, left arrow `ArrowLeftIcon`, 24px, `aria-label="Back to chats"`), **Avatar** (44px), the **name** (`header-title` / `ink`, one line) with a line under it (`caption`), and the right-hand control. The name is the screen's single `h1`.

| Variant | Who sees it | Line under the name | Right side |
|---|---|---|---|
| `user` | A user, in a chat with an expert | The expert's **headline**, one line cut with "…" | **⋮ Menu**: *Expert profile*, *Consultations* |
| `expert` | An expert, in a chat with a user | none ("typing…" when the user writes) | **Switch** for the AI twin, with a visible "AI twin" label. With the calendar flag (`compact`): a **bot icon** replaces the label and the screen's **⋮** goes after the switch, so both fit in 360px. |
| `wi` | Anyone, in the chat with the Wi agent | none | nothing (no ⋮ for now) |

- **typing…** replaces the line under the name (`caption`, `brand-blue`) when the other side is writing or the twin is generating. The line is an `aria-live="polite"` region.
- Name missing (the expert's view of a user with no name): pass "Wi user"; the avatar shows "WU". The user's phone number is never shown.
- The Wi variant shows the logo as the avatar. No footer (TabBar) in any chat screen.

- **ChatHeaderSkeleton:** the header while the chat loads or can't be shown: the back arrow and grey (`border-subtle`, pulsing) placeholders for the avatar and the two lines.
- **Twin switch** (expert): it shows the twin's **effective** state in this chat (on only if the expert's global switch, this chat's switch and the twin's remaining messages all allow it). `twin.disabled` makes it unavailable (`Switch` disabled, 50 % opacity) when there is nothing to change: the twin is paused in all chats, or it already sent its last message here. The screen says why in the Composer's notice strip ("Your AI twin is paused in all chats"). The expert writing in person turns the twin off by itself in that chat (a system line says so) and the switch follows.
- Menu items can be **disabled** (see Menu): the user variant shows "Consultations" disabled until E16.
- **Compact** (`compact`, only with the calendar flag): the "AI twin" text becomes a 20px `BotIcon` (`text-secondary`, decorative; the switch keeps the accessible name "AI twin answers in this chat"), and the ⋮ (`menuItems`, see Menu) sits after the switch. Without `compact`, the header is exactly today's: text label, switch, no ⋮.
