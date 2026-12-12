# Icons

Wi uses **[Lucide](https://lucide.dev)** (ISC license): line icons on a 24×24 grid, 2px stroke, round caps and joins, `currentColor`. It matches the Iconography rule in `../../README.md`.

## The set

Screens use only these. To add one, pick it on lucide.dev, add it here and to `src/components/ui/icons.tsx` in the same change.

| Wi name | Lucide icon | Used for |
|---|---|---|
| `CheckIcon` | `check` | Done, selected, verified, step complete |
| `CloseIcon` | `x` | Remove a value chip, close |
| `PlusIcon` | `plus` | Add an item ("Add +", AddField) |
| `InfoIcon` | `info` | InfoTip |
| `ShieldIcon` | `shield` | Privacy callouts |
| `ShieldCheckIcon` | `shield-check` | TrustNote |
| `TrashIcon` | `trash-2` | Discard (voice recording, offerings) |
| `AlertTriangleIcon` | `triangle-alert` | A warning line that needs the expert's attention (Google Calendar couldn't be read) |
| `PauseIcon` | `pause` (filled) | Pause a recording — filled like a media control |
| `PencilIcon` | `pencil` | Editable value (prices) |
| `StarIcon` | `star` | Rating an answer the expert approved (1–5) |
| `SparkleIcon` | `sparkles` | Made by AI (onboarding: "Ideas you can mention"); in chats, the user-side mark next to a twin message's time (D23) |
| `MicIcon` | `mic` | Voice input, resume recording |
| `ChevronLeftIcon` | `chevron-left` | WeekStrip: the previous week |
| `ChevronRightIcon` | `chevron-right` | NavRow; WeekStrip: the next week |
| `ChevronDownIcon` | `chevron-down` | Selects, "More" / "Less" |
| `LinkIcon` | `link` | LinkField |
| `UploadIcon` | `upload` | CV upload |
| `CalendarIcon` | `calendar` | Google Calendar, consultations |
| `FolderIcon` | `folder` | Documents (not used in the onboarding today) |
| `VideoIcon` | `video` | A video source in the twin training |
| `UserIcon` | `user` | Name and profile; Profile tab |
| `BankIcon` | `landmark` | Bank payout |
| `ClockIcon` | `clock` | In review (verification); a message still sending (Ticks) |
| `IdCardIcon` | `id-card` | Identity check |
| `AwardIcon` | `award` | Professional credential (registration, license) |
| `LockIcon` | `lock` | A step that opens later |
| `UsersIcon` | `users` | People who asked (missed demand) |
| `WalletIcon` | `wallet` | Getting paid |
| `ArrowLeftIcon` | `arrow-left` | Back in a chat header (an arrow, not a chevron) |
| `MoreVerticalIcon` | `ellipsis-vertical` | The ⋮ menu button (chat list, chat header) |
| `PinIcon` | `pin` | Pinned chat; "Pin" in the selection bar |
| `PinOffIcon` | `pin-off` | "Unpin" in the selection bar |
| `CheckCheckIcon` | `check-check` | Delivered / read ticks (Ticks); `CheckIcon` is the single "sent" tick |
| `SendIcon` | `send` | Send button in the Composer |
| `BotIcon` | `bot` | Twin tab; the twin switch in the expert's chat header |
| `BotOffIcon` | `bot-off` | AI twin paused (chat list row, selection bar "Twin off") |
| `MessageCircleIcon` | `message-circle` | Chats tab |
| `SettingsIcon` | `settings` | Settings tab |

## Rules

- Default size **20px**. 18px inside a 44px icon tile or next to `callout-text`; 12–16px inside badges, checkboxes and progress dots; 22px in round recorder buttons.
- Stroke stays 2px. Only ticks inside small filled circles go to 2.5–3px so they read at 10–16px.
- Color comes from the text: `brand-blue` in tiles and actions, `success` in TrustNote, `white` on filled buttons.
- Decorative by default (`aria-hidden`). An icon-only button gets an `aria-label` on the button.
- Never emoji. Never redraw third-party marks (Google, LinkedIn): generic icon plus the name in text.
- Code: import from `@/components/ui`, never straight from `lucide-react`, so the set and the 20px default stay in one place.
