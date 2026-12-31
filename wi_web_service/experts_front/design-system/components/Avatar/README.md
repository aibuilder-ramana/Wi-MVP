# Avatar

A rounded-square photo, or the person's initials on `tint-blue` / `brand-blue` when there's none.

- **sm** 20px with `tag` initials (chat sender line). **md** 44px with `label` initials (chat header, small cards). **list** 48px (`size-avatar-list`) with `label` initials (chat list rows). **lg** 60px with `h3` initials (name screen, profile matches).
- Always the `wi-avatar` class (components.css): the side's `radius-md`, never more than a quarter of the size. Never `rounded-full`. Decorative next to the name: empty alt, the name is written beside it.
- **Initials rule:** the first letter of each of the first two words, in capitals. Name and surname → 2 letters ("Arjun Mehta" → **AM**; "María José del Río" → **MJ**); a single name → 1 letter ("Arjun" → **A**). No name: the caller passes **"Wi user"** (initials **WU**); an empty name falls back to the same.
- **The Wi agent** uses the Wi logo (`logo`) on `surface-card` with a 1px `border-subtle`, at 60% of the box.
- Never a generic silhouette when we know the name.
