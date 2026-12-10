# DayChips

The seven days of the week, for the expert's availability: Mon … Sun, multi-select.

- `role="group"`, seven equal-width buttons in one row (`grid-cols-7`, 4px gap), each at least 44px tall (`size-touch`), `radius-md`, `label`.
- **Selected**: `brand-blue` fill with white text and `aria-pressed="true"`. **Unselected**: `surface-card` with a `border-control` border and `ink` text; hover border `brand-blue`.
- Values are `1` (Monday) … `7` (Sunday), matching the backend's weekday order. Any number of days can be selected, including none.
- Below 390px the seven columns still fit: the labels are three letters and the chips never wrap.
