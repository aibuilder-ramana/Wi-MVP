"""A WhatsApp message carrying a verification ref ("Hi Wi! Ref 7K4M-2QXD"):
the website's expert sign-up asked the person to send it, to prove their
number (wi_common/whatsapp_verify.py). Wi records where it came from and
replies on WhatsApp; the website, waiting, sees the outcome.

    verified  "Your number is verified ..." + a resume link (one-time, for
              the phone's own browser)
    mismatch  the message came from another number than the one typed: the
              person chooses on the website
    unknown   no such live ref (expired, mistyped): start again
"""
import asyncio
import logging

from wi_common import whatsapp_verify as verify
from wi_common.db.session import db_manager
from wi_super_root.config import get_settings
from wi_super_root.whatsapp.send import send_text_message

logger = logging.getLogger("wi_super_root.whatsapp.verify_ref")

VERIFIED = ("Welcome to Wi! Your number is verified, and your notifications will arrive here.\n\n"
            "Resume onboarding: {link}\n\nThis secure link is just for you.")
MISMATCH = ("Got it. This message came from a different number than the one you entered - "
            "go back to your browser to choose which number to use.")
UNKNOWN = "That code has expired. Please start again on the website."
RESUME_PATH = "/expert-signup"


def resume_link(token: str) -> str:
    # In the fragment, never the query: it isn't sent to the server or kept in logs.
    return f"{get_settings().app.web_service_url.rstrip('/')}{RESUME_PATH}#resume={token}"


async def handle(from_number: str, ref: str) -> None:
    """Records the message and replies on WhatsApp."""
    async with db_manager.session() as session:
        received = await verify.receive(session, ref, from_number)
        await session.commit()
    text = {"verified": lambda: VERIFIED.format(link=resume_link(received.resume_token or "")),
            "mismatch": lambda: MISMATCH, "unknown": lambda: UNKNOWN}[received.outcome]()
    await asyncio.to_thread(send_text_message, from_number, text)
    logger.info("whatsapp verification message", extra={"outcome": received.outcome, "purpose": received.purpose})
