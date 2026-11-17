"""One stored time zone; a weaker source never replaces a stronger one:
user > calendar > phone."""
import pytest

from wi_common.utils.timezones import e164, phone_timezone, with_timezone


def test_signup_takes_the_zone_from_the_country_code():
    assert phone_timezone(e164("918307952536")) == "Asia/Kolkata"
    assert phone_timezone(e164("+44 7700 900123")) == "Europe/London"
    assert phone_timezone(e164("14155550100")) is None          # +1: several zones
    assert with_timezone({}, phone_timezone(e164("918307952536")), "phone") == {
        "timezone": "Asia/Kolkata", "timezone_source": "phone",
    }


@pytest.mark.parametrize("current,zone,source,expected", [
    ({"timezone": "Asia/Kolkata", "timezone_source": "phone"}, "Europe/Berlin", "calendar", "Europe/Berlin"),
    ({"timezone": "Europe/Berlin", "timezone_source": "calendar"}, "Asia/Kolkata", "phone", None),
    ({"timezone": "Europe/London", "timezone_source": "user"}, "Europe/Berlin", "calendar", None),
    ({"timezone": "Europe/London", "timezone_source": "user"}, "Asia/Dubai", "user", "Asia/Dubai"),
    ({"timezone": "Europe/Berlin", "timezone_source": "calendar"}, "Asia/Dubai", "user", "Asia/Dubai"),
    ({}, "Not/AZone", "user", None),
    ({"timezone": "garbage", "timezone_source": "user"}, "Asia/Kolkata", "phone", "Asia/Kolkata"),
])
def test_stronger_sources_replace_weaker_ones_never_the_reverse(current, zone, source, expected):
    out = with_timezone({**current, "improve_with_data": False}, zone, source)
    if expected is None:
        assert out is None
    else:
        assert out["timezone"] == expected and out["timezone_source"] == source
        assert out["improve_with_data"] is False   # other settings untouched
