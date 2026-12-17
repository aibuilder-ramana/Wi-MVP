"""Signing a browser in by a WhatsApp number it has just proved - by the
6-digit code (main.py /auth/otp/verify) or by a message sent from it
(api/whatsapp_verify.py, expert sign-up). One path, so both treat a new
number, an existing account and a visitor's free chat the same way:

- a number with no account gets one (the invite cap applies, invites.py);
- a visitor's guest account (auth/guest.py) becomes that new account, or is
  folded into the number's existing one, so the free chat is kept;
- the browser gets the session cookie and loses the guest cookie.
"""
import logging
import uuid
from datetime import UTC, datetime

from fastapi import HTTPException, Request, Response

from wi_common.db.session import db_manager
from wi_common.utils.phone import find_user_by_phone, normalize_phone_number
from wi_web_service.auth import guest, invites
from wi_web_service.auth.merge import merge_accounts
from wi_web_service.auth.session import issue_session_cookie

logger = logging.getLogger("wi_web_service.auth.phone_signin")


async def sign_in_by_phone(request: Request, response: Response, raw_phone: str, *, how: str,
                           invite_code: str | None = None) -> tuple[uuid.UUID, str | None]:
    """(the account's id, its name). 403 when a new number may not sign up."""
    phone = normalize_phone_number(raw_phone)
    visitor = await guest.guest_or_none(request)
    async with db_manager.session() as session:
        invited_by_id = None
        if await find_user_by_phone(session, phone) is None:
            try:
                invited_by_id = await invites.resolve_inviter(session, phone, invite_code)
            except invites.SignupNotAllowed as error:
                raise HTTPException(status_code=403, detail=str(error)) from error
        user, fold = await guest.adopt_or_merge(session, visitor, phone, invited_by_id)
        now = datetime.now(UTC)
        user.last_login_at = now
        if how == "whatsapp_message":
            user.whatsapp_linked_at = now           # a message came from this number: WhatsApp works on it
        user_id, name = user.id, user.name
        await session.commit()
    if fold is not None:
        await merge_accounts(fold, user_id)          # the guest's messages join the number's account
    logger.info("signed in by whatsapp number", extra={"user_id": str(user_id), "how": how,
                                                       "from_guest": visitor is not None})
    if visitor is not None:
        guest.clear_guest_cookie(response)
    issue_session_cookie(response, user_id)
    return user_id, name
