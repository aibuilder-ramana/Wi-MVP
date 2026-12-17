"""Website settings: the time zone picker and its server-side check."""
import pytest
from fastapi import HTTPException

from wi_web_service.api.settings import check_timezone
from wi_web_service.legacy.app_ui import render_settings_page


@pytest.mark.parametrize("zone", ["Asia/Kolkata", "America/New_York", None])
def test_real_zones_are_accepted(zone):
    check_timezone(zone)


@pytest.mark.parametrize("zone", ["London time", "", "Mars/Olympus", "../../etc/passwd"])
def test_anything_else_is_refused(zone):
    with pytest.raises(HTTPException) as err:
        check_timezone(zone)
    assert err.value.status_code == 400


def test_the_settings_page_has_the_picker_wired_to_the_settings_api():
    html = render_settings_page()
    assert 'id="tzSelect"' in html and 'onchange="saveTimezone(this.value)"' in html
    assert "Automatic" not in html and "Wi reads times" not in html
    assert "Choose your time zone" in html
    assert "JSON.stringify({timezone: zone})" in html and "me.timezone" in html
