# NextConsultationCard

The expert's next consultation, at the top of Calendar: the only card with a blue border.

- `surface-card`, `radius-xl`, `border-emphasis` in `brand-blue`, 16px padding.
- Overline (`type-overline` / `brand-blue`): **"NEXT · TODAY 4:00 PM"**, **"NEXT · TOMORROW 10:00 AM"**, the weekday and date, or **"STARTING SOON"** when it begins in 10 minutes or less.
- Avatar (48px, `size-avatar-list`), name in `label` / `ink` and the chat's topic in `caption` / `text-secondary`, both one line.
- Footer line: duration · price (`caption`, tabular numbers) and the **Open** action (`TextAction`, `brand-blue`) that opens the consultation page.
- The card always shows one consultation (the first not finished); an already-started one stays until its end.
- Texts arrive formatted from the server (hours in the expert's time zone, money already formatted).
