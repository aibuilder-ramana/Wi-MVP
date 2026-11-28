"""Markdown -> WhatsApp formatting, applied to every reply just before it
is sent (pipeline.send_agent_reply).

Models write Markdown even when told not to, and WhatsApp shows it as raw
symbols: a reply on 2026-11-27 arrived with "### Warm & Beachy Escapes"
and "**Miami, FL:**" (which WhatsApp renders as a bold "*Miami, FL:*").
WhatsApp's own formatting is *bold*, _italic_, ~strike~, ```mono``` and
"- " / "* " bullets; this rewrites the Markdown that has an equivalent
and leaves everything else alone.
"""
import re

_HEADING = re.compile(r"^[ \t]*#{1,6}[ \t]+(.+?)[ \t#]*$", re.MULTILINE)
_DOUBLE_STAR = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")
_DOUBLE_UNDERSCORE = re.compile(r"__(?=\S)(.+?)(?<=\S)__")
_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)")
_HRULE = re.compile(r"^[ \t]*(?:-{3,}|\*{3,}|_{3,})[ \t]*$\n?", re.MULTILINE)
_BLANK_RUN = re.compile(r"\n{3,}")


def _heading(match: re.Match[str]) -> str:
    text = match.group(1).replace("*", "").strip()
    return f"*{text}*" if text else ""


def to_whatsapp(text: str) -> str:
    if not text:
        return text
    text = _DOUBLE_STAR.sub(r"*\1*", text)
    text = _DOUBLE_UNDERSCORE.sub(r"_\1_", text)
    text = _HEADING.sub(_heading, text)
    text = _LINK.sub(lambda m: m.group(2) if m.group(1).strip() == m.group(2) else f"{m.group(1)} ({m.group(2)})", text)
    text = _HRULE.sub("", text)
    return _BLANK_RUN.sub("\n\n", text).strip()
