# SelectionBar

The chat list header while chats are selected (after a long-press). It replaces the normal header.

- Left: a ✕ (44px, `aria-label="Cancel selection"`) and "**3 selected**" in `header-title` (an `aria-live="polite"` region, so the count is announced). Right: the actions. **Pin** / **Unpin** is an icon + `action-text` label in `brand-blue`, 44px tall. The twin is a **Switch** with the visible label "AI twin" (`role="switch"`, not a text button): on when every selected chat has the twin on; with "Select all chats" it shows the global twin. Flipping it keeps the selection so the new state stays in sight; while the request runs it is disabled and shows what was asked.
- The **AI twin switch** only appears when every selected chat is one where the viewer is the expert. **Pin** works on any chat, including Wi's.
- Directly under the header, the **Select all chats** row (a `role="checkbox"`; circle `brand-blue` with a tick when on). Only an expert sees it. Selecting all leaves only the **AI twin switch** (that is the global pause), so Pin disappears.
- Tap ✕ or Back to leave selection mode. Selected rows are marked in ChatListItem (`tint-selected` + a tick on the avatar).
