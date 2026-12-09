# TimeRangeField

One availability range: **From** and **To** time selects, in 30-minute steps.

- Two native `<select>`s side by side (`h-input`, `radius-md`, `border-control`, `surface-card`), each with a visible `caption` label ("From", "To") and the `ChevronDownIcon` on the right. "to" sits between them, aligned with the selects.
- Options every 30 minutes from 00:00 to 11:30 PM; the end also offers **Midnight** (1440). **From** only offers times before **To**, and **To** only times after **From**, so the range is always valid.
- Hours are wall-clock times in the expert's time zone; the screen shows the zone under the field ("Times in America/New_York").
- `onChange(startMinute, endMinute)` returns minutes from midnight (multiples of 30).
- In v0 the same range applies to every selected day (one range per availability).
