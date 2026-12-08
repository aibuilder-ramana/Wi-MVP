# ProfileHeader · ProfileSection

The expert's public profile (what the user sees from the chat's ⋮ → Expert profile). Composed of:

- **ScreenHeader with a back arrow** (`onBack`): "Expert profile", the arrow replaces the logo and returns to the chat.
- **ProfileHeader**: a 60px `Avatar` (**lg**; photo or initials), then the **name** in `h2` / `ink` (the screen's one h1), the headline in `body` / `text-secondary` and one line of facts in `caption` / `text-muted`, joined with " · " ("Mumbai · 8 years of experience"). Facts that are missing are left out. When the expert is verified (a real person checked by Wi), the `Badge` **verified** ("Verified by Wi") sits right under the name: **one badge for the whole profile** (`verified` prop).
- **ProfileSection**: a titled block, the title in `h3` / `ink` (an h2 in the page): **About** (text in `body` / `text-secondary`), **Expertise**, **Consultations**. A section with no data is not drawn (except Consultations: "No consultations yet.").
- **Expertise** rows: `surface-card`, 1px `border-subtle`, `radius-xl`, only the name in `label`. **No badge per expertise.** The server sends only the expertises Wi backs (no credential needed, or the credential verified); one whose credential is not verified is not shown at all.
- **Consultations**: plain `ConsultationRow`s (duration and price).

Nothing private is ever shown here (email, phone, Google, documents): the server does not send it.
