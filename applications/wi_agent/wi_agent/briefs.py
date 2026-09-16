"""Fixed "Wi Briefs" and custom-brief prompt construction.

Ported 1:1 from the BRIEFS/LABELS constants and createBrief()/sendBrief() in
design/Wi-MVP.dc.html's script block.
"""

import re

# brief key -> the prompt sent to the model
BRIEFS: dict[str, str] = {
    "day": "Give me my Day Ahead brief.",
    "recap": "Give me Yesterday's Recap.",
    "travel": "Give me my Travel Brief for my upcoming trip.",
    "meeting": "Give me my Weekly Meeting Brief.",
    "spending": "Give me my Monthly Spending Brief.",
    "payments": "Give me my Pending Payments Brief.",
}

# brief key -> the label shown in the chat log / UI
LABELS: dict[str, str] = {
    "day": "Day Ahead Brief",
    "recap": "Yesterday's Recap",
    "travel": "Travel Brief",
    "meeting": "Weekly Meeting Brief",
    "spending": "Monthly Spending Brief",
    "payments": "Pending Payments Brief",
}

_BOLD_RE = re.compile(r"\*\*(.*?)\*\*")
_ITALIC_RE = re.compile(r"\*(.*?)\*")
_HEADING_RE = re.compile(r"^#+\s*", re.MULTILINE)


def clean_markdown(text: str) -> str:
    """Strip markdown bold/italic/headers, matching the mockup's regex chain."""
    text = _BOLD_RE.sub(r"\1", text or "")
    text = _ITALIC_RE.sub(r"\1", text)
    text = _HEADING_RE.sub("", text)
    return text.strip()


def build_custom_brief_prompt(instructions: str, sources: list[str], cadence: str, name: str) -> str:
    """Assemble a custom brief's model prompt, matching createBrief()'s template."""
    prompt = instructions.strip()
    if sources:
        prompt += f" Use these data sources: {', '.join(sources)}."
    prompt += f' Cadence: {cadence}. Title this brief "{name.strip()}".'
    return prompt
