# ChatListHeader

The normal header of the chat list (`/chats`): the Wi logo on the left, the ⋮ menu on the right. It is the only header with the logo in the chats area: Twin, Profile and Settings carry just their title (ScreenHeader without logo).

- Bar: `surface-card`, 1px `border-subtle` below, at least 64px tall. Logo at 32px with 16px of space on the left (mark, never recolored); the Menu button is 44px with 8px on the right.
- The ⋮ opens `Menu`. Today it is empty and says "Nothing here yet" (the options, like the "as user / as expert" filter, come later).
- In selection mode (long-press on a row) `SelectionBar` replaces this header.
