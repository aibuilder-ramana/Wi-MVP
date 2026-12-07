"""One time zone per user (users.timezone); a weaker source never replaces a
stronger one: user > calendar > phone."""
import pytest

from wi_common.db.models import User
from wi_common.utils.timezones import e164, phone_timezone, phone_zone_choices, valid_timezone


def test_signup_takes_the_zone_from_the_country_code():
    assert phone_timezone(e164("918307952536")) == "Asia/Kolkata"
    assert phone_timezone(e164("+44 7700 900123")) == "Europe/London"
    assert phone_timezone(e164("14155550100")) is None          # +1: several zones
    user = User()
    assert user.set_timezone(phone_timezone(e164("918307952536")), "phone")
    assert (user.timezone, user.timezone_source) == ("Asia/Kolkata", "phone")


def test_a_country_with_several_zones_offers_its_main_ones():
    assert phone_zone_choices(e164("14155550100")) == ("America/New_York", "America/Chicago", "America/Los_Angeles")
    assert phone_zone_choices(e164("61412345678"))[0] == "Australia/Sydney"
    assert phone_zone_choices(e164("918307952536")) == ()      # one zone: phone_timezone has it
    assert phone_zone_choices(e164("2125551234")) == ()        # not known: the user types their city
    assert phone_zone_choices(None) == ()
    for code in ("1", "7", "61", "55", "52", "62"):
        zones = phone_zone_choices(f"+{code}5550100")
        assert 1 <= len(zones) <= 3 and all(valid_timezone(z) for z in zones)


@pytest.mark.parametrize("current,zone,source,changed,expected", [
    (("Asia/Kolkata", "phone"), "Europe/Berlin", "calendar", True, ("Europe/Berlin", "calendar")),
    (("Europe/Berlin", "calendar"), "Asia/Kolkata", "phone", False, ("Europe/Berlin", "calendar")),
    (("Europe/London", "user"), "Europe/Berlin", "calendar", False, ("Europe/London", "user")),
    (("Europe/London", "user"), "Asia/Dubai", "user", True, ("Asia/Dubai", "user")),
    (("Europe/Berlin", "calendar"), "Asia/Dubai", "user", True, ("Asia/Dubai", "user")),
    ((None, None), "Not/AZone", "user", False, (None, None)),
    (("garbage", "user"), "Asia/Kolkata", "phone", True, ("Asia/Kolkata", "phone")),
    (("Asia/Kolkata", "phone"), "Asia/Kolkata", "phone", False, ("Asia/Kolkata", "phone")),
])
def test_stronger_sources_replace_weaker_ones_never_the_reverse(current, zone, source, changed, expected):
    user = User(timezone=current[0], timezone_source=current[1])
    assert user.set_timezone(zone, source) is changed
    assert (user.timezone, user.timezone_source) == expected
