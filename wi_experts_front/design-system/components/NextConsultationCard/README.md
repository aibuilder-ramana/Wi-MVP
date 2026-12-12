# NextConsultationCard

The expert's next consultation, at the top of Calendar: the only card with a blue border.

- `surface-card`, `radius-xl`, `border-emphasis` in `brand-blue`, 16px padding.
- Overline (`type-overline` / `brand-blue`): **"NEXT · TODAY 4:00 PM"**, **"NEXT · TOMORROW 10:00 AM"**, the weekday and date, or **"STARTING SOON"** when it begins in 10 minutes or less (the server's Join state decides it, not the device clock).
- Avatar (48px, `size-avatar-list`), name in `label` / `ink` and the chat's topic in `caption` / `text-secondary`, both one line.
- Footer line: duration · price (`caption`, tabular numbers) and the **Open** action (`TextAction`, `brand-blue`) that opens the consultation page. While the Meet room is open, the action becomes **Join Google Meet** (a text link) and the whole card still opens the consultation page.
- The card always shows one consultation (the first not finished); an already-started one stays until its end. At `ends_at` the next one replaces it; the "ended" state of the room is seen in the chat and the consultation page, not here.
- Texts arrive formatted from the server (hours in the expert's time zone, money already formatted).
