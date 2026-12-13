# SourceRow

One source of the twin: its type, its status and whose voice it is.

- A 44px `IconTile` with the type icon: `LinkIcon` (link), `FolderIcon` (file), `VideoIcon` (video), `UserIcon` (profile).
- Title in `label`; one line under it with a status tag and the role: **"I made this"** (`own`) or **"Someone I follow"** (`reference`), plus an optional detail ("12 points").
- Status tags: **Reading…** (`tint-blue` / `brand-blue`), **To review** (`warning-tint`), **Active** (`success-tint`), **Couldn't read** (`danger` border / `danger-text`).
- With `href` it is a link to the source review (`/twin/source?s={id}`) and shows a chevron; without it, a read-only row.
- Never show the source's URL or its content in the row; the title is enough.
