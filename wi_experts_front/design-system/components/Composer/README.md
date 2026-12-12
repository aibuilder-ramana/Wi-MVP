# Composer

The message box at the bottom of a chat: a growing text field and a round send button. (Voice and attachments are not in this version.)

- `surface-card` bar with a `border-subtle` top hairline and `space-3` padding. Field: `body-lg` (16px, so iOS does not zoom), `surface-page` fill, 1px `border-control`, `radius-xl`, 44px tall growing up to about 5 lines, then it scrolls.
- Send: 44px round button, `brand-blue` with a white `Send` icon; when the field is empty it is `disabled-fill` / `disabled-ink` and disabled. `aria-label="Send message"`.
- **Enter** sends and Shift+Enter makes a new line on a computer; on a phone keyboard Enter stays a new line and the send button sends.
- **Status strip** above the field (`caption`, `ink-strong-blue` on `tint-blue-soft`), only when there is something to say, e.g. "Your AI twin is paused in all chats." (on the expert's side: why the twin switch is disabled). The user's chat has no strip: who answers is said by the system lines in the thread. It is an `aria-live="polite"` region.
- In the Wi row it says "Message Wi" and is disabled while Wi answers; with no WhatsApp number on the account (no conversation with Wi) it is disabled and the strip says why.
- Offline: the Composer still works; the sent message shows the clock tick (see Ticks) until the server has it.
- Bottom padding respects the phone's safe area (`pb-safe`).

- `onChange` gives the screen the text on every edit (and "" after sending): the chat sends the "typing…" signal from it (at most once every 2.5 s) and clears it when the field is emptied or sent.
- The field's height is its content plus its 1px borders, so an empty field never shows a scroll bar.
