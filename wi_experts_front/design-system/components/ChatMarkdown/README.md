# ChatMarkdown

The AI twin's and the Wi agent's text inside their bubbles: **simple Markdown**, drawn safely. `body` text (15px), the bubble's own colours.

- **Supported:** paragraphs (a single newline is a line break), **bold**, *italic*, `code`, bullet lists (`-`, `*`, `+`), numbered lists, links, fenced code, and `#` headings (drawn as bold text, never bigger). **Not supported, on purpose:** tables, images, HTML.
- **Safe by construction:** the text is parsed into a tree and drawn as React elements; raw HTML in a message (`<script>`, `<img onerror>`) shows as plain text, never runs. Links are checked: only `https:`, `http:` and `mailto:` plus this app's own routes work; `javascript:`, `data:` and anything odd show only the label.
- **Links:** `brand-blue`, underlined. **External** links open in a new tab with `rel="noopener noreferrer"`. **In-app** links (`/c/...`, `/experts/...`, or an absolute link to this site that points at them) stay in the tab and go through the screen's `onInternalLink`; a modified click (ctrl, cmd, shift, middle) keeps the browser's own behaviour.
- **Long words and links wrap anywhere** (`overflow-wrap: anywhere`): a long URL never pushes the bubble past the screen.
- Lists: 20px indent, 4px between items; blocks 8px apart. Inline code sits on `tint-blue-soft`.
- Only the twin's and Wi's messages use it. The user's and the expert's own messages are plain text with their line breaks.
