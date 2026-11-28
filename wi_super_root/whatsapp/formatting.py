"""Every reply's last step before WhatsApp (pipeline.send_agent_reply):
convert what the model wrote into WhatsApp formatting, then split it into
messages that read well and fit WhatsApp's limits.

Models write Markdown even when told the style (wi_common.utils.
whatsapp_style), and WhatsApp shows it raw: a reply on 2026-11-27 arrived
with "### Warm & Beachy Escapes" and "**Miami, FL:**". to_whatsapp()
rewrites it deterministically:

    ### Heading / **Heading**      -> *Heading*
    **bold**, __italic__           -> *bold*, _italic_
    - item / * item / + item       -> • item
      - nested item                -> ◦ item (one level, indented)
    | a | b | tables               -> • *a*: b  (one bullet per row)
    [text](https://url)            -> text [1], with *Sources* listed at the end
    ?utm_source=... on links       -> removed
    ---, ***, ___ lines            -> removed
    stray ** left over             -> removed
    3+ blank lines, trailing space -> tidied

Code blocks (```) are left exactly as written.

without_emoji() is for model-written answers only (graph.reply_from_result,
research): Wi's own fixed messages keep theirs ("You're connected! ✅").

split_for_whatsapp() keeps an answer in ONE message whenever it fits in
WhatsApp's limit, and otherwise splits only between sections - never inside
a list or a paragraph - into at most MAX_MESSAGES, each under WhatsApp's
4,096-character limit. A *Sources* list stays with the answer it belongs
to whenever the two fit in one message.
"""
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

WHATSAPP_MAX_CHARS = 4096
BUTTON_BODY_MAX_CHARS = 1024   # the text of a message that carries buttons
# One answer = one WhatsApp message whenever it fits; only a longer one is
# split (between sections) into up to 3.
TARGET_CHARS = WHATSAPP_MAX_CHARS - 100
MAX_MESSAGES = 3

_FENCE = re.compile(r"(```.*?```)", re.DOTALL)
_HEADING = re.compile(r"^[ \t]*#{1,6}[ \t]+(.+?)[ \t#]*$", re.MULTILINE)
_BOLD_LINE = re.compile(r"^[ \t]*\*\*(?=\S)([^*\n]+?)(?<=\S)\*\*:?[ \t]*$", re.MULTILINE)   # a "**Heading**" line
_DOUBLE_STAR = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")
_TRIPLE_STAR = re.compile(r"\*\*\*(?=\S)(.+?)(?<=\S)\*\*\*")
_DOUBLE_UNDERSCORE = re.compile(r"__(?=\S)(.+?)(?<=\S)__")
_LINK = re.compile(r"\(?\[([^\]\n]+)\]\((https?://[^)\s]+)\)\)?")
_URL = re.compile(r"https?://[^\s)\]>]+")
_SOURCES_HEADING = re.compile(r"^\*?Sources\*?:?$", re.MULTILINE | re.IGNORECASE)
_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F900-\U0001F9FF\U00002B00-\U00002BFF]\uFE0F?[ \t]?"
)
_HRULE = re.compile(r"^[ \t]*(?:-{3,}|\*{3,}|_{3,})[ \t]*$\n?", re.MULTILINE)
_BULLET = re.compile(r"^([ \t]*)[-*+•][ \t]+(?=\S)", re.MULTILINE)
_TABLE_ROW = re.compile(r"^[ \t]*\|.*\|[ \t]*$")
_TABLE_SEPARATOR = re.compile(r"^[ \t]*\|?[ \t:]*-{2,}[ \t:]*(\|[ \t:]*-{2,}[ \t:]*)*\|?[ \t]*$")
_BLANK_RUN = re.compile(r"\n{3,}")
_TRAILING_SPACE = re.compile(r"[ \t]+$", re.MULTILINE)


def _heading(match: re.Match[str]) -> str:
    text = match.group(1).replace("*", "").strip()
    return f"*{text}*" if text else ""


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _tables_to_bullets(text: str) -> str:
    """A Markdown table becomes one bullet per row: "• *first*: rest"."""
    lines = text.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        if _TABLE_ROW.match(lines[i]) and i + 1 < len(lines) and _TABLE_SEPARATOR.match(lines[i + 1]):
            header = _cells(lines[i])
            i += 2
            while i < len(lines) and _TABLE_ROW.match(lines[i]):
                row = [c for c in _cells(lines[i])]
                first, rest = row[0].replace("*", ""), row[1:]
                labelled = [f"{h}: {v}" if h and len(header) > 2 else v for h, v in zip(header[1:], rest, strict=False) if v]
                out.append(f"- *{first}*: " + " · ".join(labelled) if labelled else f"- *{first}*")
                i += 1
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


def _bullets(text: str) -> str:
    def replace(match: re.Match[str]) -> str:
        indent = len(match.group(1).replace("\t", "    "))
        return "    ◦ " if indent >= 2 else "• "
    return _BULLET.sub(replace, text)


def clean_url(url: str) -> str:
    """Without tracking parameters (utm_*, as the search model adds)."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not k.lower().startswith("utm_")]
    return urlunsplit(parts._replace(query=urlencode(query)))


def _links_to_sources(text: str) -> str:
    """Inline [text](url) links become numbered citations, with the links
    listed once under *Sources* at the end - unless the answer already
    has its own Sources list, then each link is written as text (url)."""
    if not _LINK.search(text):
        return text
    if _SOURCES_HEADING.search(text):
        return _LINK.sub(lambda m: m.group(2) if m.group(1).strip() == m.group(2) else f"{m.group(1)} ({m.group(2)})", text)
    numbers: dict[str, int] = {}

    def cite(match: re.Match[str]) -> str:
        label, url = match.group(1).strip(), clean_url(match.group(2))
        n = numbers.setdefault(url, len(numbers) + 1)
        # A bare domain or URL as the label is just a citation.
        is_citation = " " not in label and "." in label or label == match.group(2)
        return f"[{n}]" if is_citation else f"{label} [{n}]"

    text = _LINK.sub(cite, text)
    text = re.sub(r"[ \t]+(\[\d+\])", r" \1", text)
    sources = "\n".join(f"[{n}] {url}" for url, n in numbers.items())
    return f"{text.rstrip()}\n\n*Sources*\n{sources}"


def without_emoji(text: str) -> str:
    """For model-written answers only (Wi's own fixed messages keep theirs):
    the style is professional, and the search model adds them anyway."""
    return _EMOJI.sub("", text)


def _convert(text: str) -> str:
    text = _tables_to_bullets(text)
    text = _HEADING.sub(_heading, text)
    text = _BOLD_LINE.sub(lambda m: f"*{m.group(1).strip().rstrip(':')}*", text)
    text = _TRIPLE_STAR.sub(r"*\1*", text)
    text = _DOUBLE_STAR.sub(r"*\1*", text)
    text = _DOUBLE_UNDERSCORE.sub(r"_\1_", text)
    text = _links_to_sources(text)
    text = _URL.sub(lambda m: clean_url(m.group(0)), text)
    text = _HRULE.sub("", text)
    text = _bullets(text)
    text = text.replace("**", "")
    text = _TRAILING_SPACE.sub("", text)
    return _BLANK_RUN.sub("\n\n", text)


def to_whatsapp(text: str) -> str:
    if not text:
        return text
    parts = _FENCE.split(text)       # odd indexes are code blocks: untouched
    return "".join(p if i % 2 else _convert(p) for i, p in enumerate(parts)).strip()


def _hard_split(block: str, limit: int) -> list[str]:
    """A single section longer than the limit: split at lines, then at
    sentence ends, then (only if one sentence is that long) by length."""
    pieces: list[str] = []
    current = ""
    units = block.split("\n")
    for unit in units:
        candidates = [unit] if len(unit) <= limit else re.split(r"(?<=[.!?])\s+", unit)
        for piece in candidates:
            while len(piece) > limit:
                pieces.append(piece[:limit])
                piece = piece[limit:]
            joined = f"{current}\n{piece}" if current else piece
            if len(joined) <= limit:
                current = joined
            else:
                pieces.append(current)
                current = piece
    if current:
        pieces.append(current)
    return pieces


def _pack(blocks: list[str], limit: int) -> list[str]:
    messages: list[str] = []
    current = ""
    for block in blocks:
        for piece in ([block] if len(block) <= limit else _hard_split(block, limit)):
            joined = f"{current}\n\n{piece}" if current else piece
            if len(joined) <= limit:
                current = joined
            else:
                messages.append(current)
                current = piece
    if current:
        messages.append(current)
    return messages


def _is_heading(block: str) -> bool:
    line = block.strip()
    return "\n" not in line and len(line) <= 80 and line.startswith("*") and line.endswith("*")


def _keep_headings_with_their_section(blocks: list[str]) -> list[str]:
    """A heading on its own (followed by a blank line) is joined to the
    section after it, so a message never ends on a bare heading."""
    merged: list[str] = []
    pending = ""
    for block in blocks:
        if _is_heading(block) and not pending:
            pending = block
            continue
        merged.append(f"{pending}\n\n{block}" if pending else block)   # same spacing, never apart
        pending = ""
    if pending:
        merged.append(pending)
    return merged


def _sources_stay_with_the_answer(messages: list[str], max_messages: int) -> list[str]:
    """A *Sources* list never arrives as a message of its own: it joins the
    message before it whenever both fit in one WhatsApp message."""
    if len(messages) < 2 or not _SOURCES_HEADING.match(messages[-1].split("\n", 1)[0].strip()):
        return messages
    joined = f"{messages[-2]}\n\n{messages[-1]}"
    if len(joined) <= WHATSAPP_MAX_CHARS - 100:
        return [*messages[:-2], joined]
    return messages


def split_for_whatsapp(text: str, target: int = TARGET_CHARS, max_messages: int = MAX_MESSAGES) -> list[str]:
    """One message when it fits; otherwise whole sections per message.
    Never more than max_messages, never one over WhatsApp's limit."""
    blocks = [b.strip("\n") for b in re.split(r"\n\s*\n", text) if b.strip()]
    if not blocks:
        return []
    blocks = _keep_headings_with_their_section(blocks)
    messages = _sources_stay_with_the_answer(_pack(blocks, target), max_messages)
    if len(messages) > max_messages:            # long answer: fuller messages instead of more of them
        messages = _pack(blocks, WHATSAPP_MAX_CHARS - 100)
    if len(messages) > max_messages:            # beyond ~12k characters: keep the first ones, say so
        messages = messages[:max_messages]
        messages[-1] = messages[-1][: WHATSAPP_MAX_CHARS - 60].rstrip() + "\n\n_(Answer shortened - ask me for the rest.)_"
    return messages
