"""about_me: what Wi has on file, from the user's own row - and never
their secrets. Plus LinkedIn living on the user row."""
from datetime import datetime, timezone
from types import SimpleNamespace

from wi_common.db.models import User
from wi_super_root.agent.tools.about_me_tool import describe_user

LINKEDIN = {
    "name": "Asha Rao", "headline": "Product lead at Acme", "location": "Bengaluru",
    "work_experience": [{"title": "Product lead", "company": "Acme", "dates": "2023-now"}],
    "education": [{"degree": "B.Tech", "school": "IIT Delhi", "dates": "2015-2019"}],
    "skills": ["Product", "SQL"], "summary": "Builds things.",
}


def _user(**fields):
    user = User(
        name="Asha Rao", phone_number="+918307952536", email="asha@example.com",
        hashed_password="$2b$secret-hash", invite_code="WI-ASHA", preferences={"improve_with_data": False},
    )
    user.created_at = datetime(2026, 11, 1, tzinfo=timezone.utc)
    for key, value in fields.items():
        setattr(user, key, value)
    return user


def _gmail():
    return SimpleNamespace(
        google_email="asha@gmail.com", connected_at=datetime(2026, 11, 2, tzinfo=timezone.utc),
        granted_scopes=["https://www.googleapis.com/auth/gmail.readonly",
                        "https://www.googleapis.com/auth/gmail.send",
                        "https://www.googleapis.com/auth/calendar.events"],
    )


def test_everything_on_file_is_listed_for_the_agent():
    user = _user()
    user.set_linkedin("https://www.linkedin.com/in/asha", "llm_search_v2", "RAW PAGE TEXT", LINKEDIN)
    text = describe_user(user, [_gmail()], "Asia/Kolkata", "phone")
    for expected in [
        "Name: Asha Rao", "WhatsApp number: +918307952536", "Account email: asha@example.com",
        "Joined Wi: 01 November 2026", "Time zone: Asia/Kolkata (from phone number)",
        "Connected Google account: asha@gmail.com (Gmail, Google Calendar), connected 02 November 2026",
        "LinkedIn: https://www.linkedin.com/in/asha", "Headline: Product lead at Acme",
        "Work experience: Product lead at Acme (2023-now)", "Skills: Product, SQL",
        "Lets Wi use their Wi conversations to improve Wi: no", "Their invite code: WI-ASHA",
    ]:
        assert expected in text, expected


def test_secrets_and_the_raw_linkedin_page_are_never_included():
    user = _user()
    user.set_linkedin("https://www.linkedin.com/in/asha", "llm_search_v2", "RAW PAGE TEXT", LINKEDIN)
    text = describe_user(user, [_gmail()], None, "unknown")
    assert "secret-hash" not in text and "RAW PAGE TEXT" not in text and "llm_search_v2" not in text
    assert "Time zone: not known yet" in text


def test_nothing_connected_says_so():
    text = describe_user(_user(), [], "Europe/London", "user")
    assert "Connected Google account: none" in text and "LinkedIn: not connected" in text
    assert "Time zone: Europe/London (set by the user)" in text


def test_linkedin_set_and_clear_on_the_user_row():
    user = _user()
    assert not user.has_linkedin
    user.set_linkedin("https://www.linkedin.com/in/asha", "llm_search_v2", None, LINKEDIN)
    assert user.has_linkedin and user.linkedin_profile["headline"] == "Product lead at Acme"
    user.clear_linkedin()
    assert not user.has_linkedin and user.linkedin_profile is None and user.linkedin_updated_at is None
