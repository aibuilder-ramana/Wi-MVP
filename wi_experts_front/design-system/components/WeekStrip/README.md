# WeekStrip

The week at the top of Calendar: Monday to Sunday, with a blue dot on the days that have consultations.

- `surface-card`, `radius-xl`, 1px `border-subtle`, 4px padding. A 44px `ChevronLeftIcon` button, the seven days, and a 44px `ChevronRightIcon` button (previous / next week).
- Each day is a 44px button: weekday letter in `caption` / `text-secondary`, day number in `label` / `ink`, and a 4px dot (`brand-blue`) when there is at least one booked consultation.
- **Today**: `aria-current="date"` and the day number in `brand-blue` when it is not the selected day.
- **Selected** (the day the agenda is showing): `tint-selected` fill, `border-emphasis` `brand-blue` border, `aria-pressed`. Tapping a day moves the agenda to that day.
- All seven days are shown; the arrows move one week at a time.
