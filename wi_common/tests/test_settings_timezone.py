"""Website settings: the time zone picker and its server-side check."""
import pytest
from fastapi import HTTPException

from wi_web_service.api.settings import check_timezone
from wi_web_service.app_ui import render_settings_page


@pytest.mark.parametrize("prefs", [
    {"timezone": "Asia/Kolkata"}, {"timezone": "America/New_York"}, {"timezone": None}, {"improve_with_data": False},
])
def test_real_zones_and_clearing_are_accepted(prefs):
    check_timezone(prefs)


@pytest.mark.parametrize("zone", ["London time", "", "Mars/Olympus", "../../etc/passwd"])
def test_anything_else_is_refused(zone):
    with pytest.raises(HTTPException) as err:
        check_timezone({"timezone": zone})
    assert err.value.status_code == 400


def test_the_settings_page_has_the_picker_wired_to_the_settings_api():
    html = render_settings_page()
    assert 'id="tzSelect"' in html and 'onchange="saveTimezone(this.value)"' in html
    assert "Automatic" not in html and "Wi reads times" not in html
    assert "Choose your time zone" in html
    assert "timezone: zone, timezone_source: 'user'" in html
