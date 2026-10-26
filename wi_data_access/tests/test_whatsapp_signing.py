"""Covers wi_data_access.utils.whatsapp_signing - the stateless HMAC
token scheme that replaced the WhatsAppConnectToken/WhatsAppLinkCode
tables (see that module's own docstring). Deterministic and DB-free:
mint_token/verify_token are pure functions of the signing key, the
clock, and the token string itself.
"""
import uuid

from wi_data_access.utils import whatsapp_signing as signing

_USER_ID = uuid.uuid4()


def test_a_freshly_minted_token_verifies_for_the_same_purpose():
    token = signing.mint_token("connect", _USER_ID)
    assert signing.verify_token("connect", token) == _USER_ID


def test_a_token_does_not_verify_under_a_different_purpose():
    token = signing.mint_token("link", _USER_ID)
    assert signing.verify_token("connect", token) is None


def test_a_tampered_signature_does_not_verify():
    token = signing.mint_token("connect", _USER_ID)
    user_id_part, time_step_part, sig = token.split(".", 2)
    flipped_char = "0" if sig[0] != "0" else "1"
    tampered = f"{user_id_part}.{time_step_part}.{flipped_char}{sig[1:]}"
    assert signing.verify_token("connect", tampered) is None


def test_garbage_input_does_not_verify_and_does_not_raise():
    assert signing.verify_token("connect", "not-a-real-token") is None
    assert signing.verify_token("connect", "") is None
    assert signing.verify_token("connect", "a.b.c") is None


def test_a_token_from_too_far_in_the_past_does_not_verify():
    old_step = signing._time_step() - signing._WINDOW_LEEWAY - 1
    forged = f"{_USER_ID}.{old_step}.{signing._sign('connect', _USER_ID, old_step)}"
    assert signing.verify_token("connect", forged) is None


def test_a_token_from_within_the_leeway_window_still_verifies():
    recent_step = signing._time_step() - signing._WINDOW_LEEWAY
    forged = f"{_USER_ID}.{recent_step}.{signing._sign('connect', _USER_ID, recent_step)}"
    assert signing.verify_token("connect", forged) == _USER_ID


def test_a_token_from_the_future_does_not_verify():
    future_step = signing._time_step() + 1
    forged = f"{_USER_ID}.{future_step}.{signing._sign('connect', _USER_ID, future_step)}"
    assert signing.verify_token("connect", forged) is None
