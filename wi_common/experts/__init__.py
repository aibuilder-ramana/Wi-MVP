"""Wi Expert: the mock expert pool and their (mock) digital twin answers.

Shared by wi_super_root (which recommends experts on WhatsApp) and
wi_web_service (which renders the /expert/{token} pages).
"""
from .catalog import EXPERTS, Expert, avatar_url, get_expert, twin_answer

__all__ = ["EXPERTS", "Expert", "avatar_url", "get_expert", "twin_answer"]
