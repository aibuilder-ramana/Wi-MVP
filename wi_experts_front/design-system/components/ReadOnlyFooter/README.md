# ReadOnlyFooter

Takes the **Composer**'s place at the bottom of a chat the person can only read here: the Wi row (`/chat?c=wi`), the user's conversation with Wi, which they continue in the Wi app (D35). No text field.

- The Composer's bar: `surface-card`, a `border-subtle` top hairline, `space-3` padding, bottom padding for the phone's safe area (`pb-safe`).
- One line (`caption`, `text-secondary`, centred) saying where the conversation goes on: "Read-only here. Keep talking to Wi in the Wi app."
- Under it, the chat's one main action: a primary **Button** at full width. In the Wi row it is **Continue with Wi**, a link out of this app to the Wi app at `/` (Button `external`).
- `space-2` between the line and the button.
