"""The founding cohort - people who get into Wi with no invite link at all,
because there's nobody yet to have invited them (see auth/invites.py).
Deliberately just a hardcoded list in code, not a database table or admin
UI: this only ever matters for a small, known set of people once, and
every one of them gets their own real invite_code (see
wi_data_access.utils.phone.find_or_create_user_by_phone) the moment their
account is created, so the chain runs entirely on ordinary invite links
from that point on.

To add someone: put their phone number below in E.164 (e.g. "+14155551234")
and redeploy.
"""
INITIAL_USER_PHONE_NUMBERS: frozenset[str] = frozenset({
    "+918307952536",  # founder - first account, testing OTP
})
