"""internal_auth's whole job: a token minted for one bot must verify for
that bot and no other, and an expired/tampered token must be rejected -
these are the properties the Wi-Bots credential boundary actually depends
on (see internal_auth.py's module docstring).
"""
import time
import uuid

import pytest

from wi_data_access.utils.internal_auth import (
    InvalidInternalToken,
    issue_internal_token,
    verify_internal_token,
)

USER_ID = uuid.uuid4()


def test_issued_token_verifies_for_its_own_audience():
    token = issue_internal_token(USER_ID, "google_connection_1", "wi-email", ["gmail.read"])
    claims = verify_internal_token(token, "wi-email")

    assert claims.user_id == USER_ID
    assert claims.account_id == "google_connection_1"
    assert claims.audience == "wi-email"
    assert claims.permissions == frozenset({"gmail.read"})
    assert claims.request_id


def test_token_rejected_for_a_different_audience():
    """A token minted for wi-email must not work against wi-calendar, even
    though both read the same signing key - this is the whole point of
    binding audience into the token.
    """
    token = issue_internal_token(USER_ID, "google_connection_1", "wi-email", ["gmail.read"])
    with pytest.raises(InvalidInternalToken):
        verify_internal_token(token, "wi-calendar")


def test_expired_token_is_rejected():
    # exp is second-granularity (standard JWT NumericDate truncation), so a
    # 1.5s margin can land inside the same truncated second as issuance on
    # a loaded machine - 2.5s against a 1s TTL leaves real margin either
    # side of that boundary.
    token = issue_internal_token(USER_ID, "google_connection_1", "wi-email", ["gmail.read"], ttl_seconds=1)
    time.sleep(2.5)
    with pytest.raises(InvalidInternalToken):
        verify_internal_token(token, "wi-email")


def test_tampered_token_is_rejected():
    token = issue_internal_token(USER_ID, "google_connection_1", "wi-email", ["gmail.read"])
    tampered = token[:-4] + ("A" if token[-4] != "A" else "B") + token[-3:]
    with pytest.raises(InvalidInternalToken):
        verify_internal_token(tampered, "wi-email")


def test_each_token_gets_a_distinct_request_id():
    token_a = issue_internal_token(USER_ID, "acct", "wi-email", [])
    token_b = issue_internal_token(USER_ID, "acct", "wi-email", [])
    assert verify_internal_token(token_a, "wi-email").request_id != verify_internal_token(token_b, "wi-email").request_id
