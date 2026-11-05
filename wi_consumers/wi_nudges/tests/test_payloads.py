import uuid

import pytest

from wi_nudges import payloads


def test_round_trip():
    occ = str(uuid.uuid4())
    assert payloads.decode(payloads.encode("done", occ)) == payloads.Payload("done", occ, None)
    assert payloads.decode(payloads.encode("snzto", occ, "1h")) == payloads.Payload("snzto", occ, "1h")


def test_payloads_fit_a_template_quick_reply():
    assert len(payloads.encode("snzto", str(uuid.uuid4()), "tm9")) <= payloads.MAX_PAYLOAD_LENGTH


@pytest.mark.parametrize("raw", ["", "social_yes:abc", "nudge:bogus:1", "nudge:done", "nudge:done:", "nudge:done:1:2:3", None])
def test_foreign_or_malformed_payloads_are_rejected(raw):
    assert payloads.decode(raw) is None


def test_prefix_detection_routes_only_nudge_taps():
    assert payloads.is_nudge_payload("nudge:done:1")
    assert not payloads.is_nudge_payload("social_yes:1")


def test_unknown_action_cannot_be_encoded():
    with pytest.raises(ValueError):
        payloads.encode("explode", "1")
