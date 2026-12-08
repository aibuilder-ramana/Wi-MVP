# TabBar

The footer navigation of the app. **Expert:** Chats · Twin · Profile · Settings. **User:** Chats · Profile. Two or four items, never three or five.

- `surface-card`, 1px `border-subtle` on top, `shadow-footer`. Each item is a link of at least 44px: a 20px icon over a `caption` label, equal widths.
- **Active** item: `brand-blue` icon and label, label in semibold, `aria-current="page"`. Inactive: `text-secondary` (6.3:1 on white).
- Icons: `MessageCircleIcon` (Chats), `BotIcon` (Twin), `UserIcon` (Profile), `SettingsIcon` (Settings).
- Safe area: bottom padding `env(safe-area-inset-bottom)` (the `pb-safe` utility), so the home indicator never covers the labels. This only has a value when the page sets `viewport-fit=cover` in its viewport; the app shell must set it.
- **Not shown** in an individual chat, the expert's profile seen by a user, or the login: those screens have their own header and no footer.
- Header titles of Twin, Profile and Settings carry only the title ("Twin", "Profile", "Settings").
