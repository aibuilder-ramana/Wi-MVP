"""How every Wi answer should look on WhatsApp: one style, in one place.

Used in the prompt of everything that writes a reply (the agent, the quick
web search, Exa research). WhatsApp renders *bold*, _italic_, ~strike~,
`code`, "- " / "1. " lists and "> " quotes. It does not render headings,
tables, Markdown links or **double asterisks** - those arrive as raw
symbols. wi_super_root's whatsapp_format.to_whatsapp() converts any that
slip through anyway, and splits long answers at section boundaries.

Limits (Meta Cloud API): a text message is at most 4,096 characters; the
body of a message with buttons at most 1,024.
"""

WHATSAPP_STYLE = """How to format the reply (WhatsApp shows only this formatting):
- A one-line fact or a quick reply: just write it, with the key fact in *bold*. No headings.
- A longer answer, laid out like a clean professional note:
  1. Start with a one-line direct answer, in *bold*.
  2. Then short sections separated by a blank line. Each section starts with a heading on its own line in *bold* (e.g. *Best options*), followed by a short paragraph (1-2 sentences) and/or bullet points.
  3. Bullets start with "- ", one idea each, at most two lines. Steps in order use "1. ", "2. ".
  4. Put key facts (prices, dates, names, numbers) in *bold*, sparingly.
- Bold and italic use ONE symbol: *bold*, _italic_. Never **double asterisks**, # headings, tables, nested bullets, horizontal lines or [text](link) links - write a link as the plain URL.
- No emojis. Keep it under about 1,200 characters unless the user asked for detail."""
