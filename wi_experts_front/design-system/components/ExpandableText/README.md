# ExpandableText

Long text the reader already knows (their own "about" on the profile screen): two lines, then **More** / **Less**.

- Clamped to 2 lines; the toggle is a **TextAction** right under the text, **aligned right**, in `action-text` (13px) with a chevron after the label that flips; `aria-expanded`.
- The toggle only appears when the text is really cut.
- Use it to make room for what the person needs to check (tags, chips), not to hide things they haven't seen.
