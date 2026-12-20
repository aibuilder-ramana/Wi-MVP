"""The user's context for the expert matcher (wi_common/experts/user_context.py):
small, labelled, and never the name, contacts or past jobs."""
from types import SimpleNamespace

from wi_common.experts.user_context import UserMatchContext, from_user


def _user(**fields):
    base = {"name": "Asha Rao", "email": "asha@example.com", "phone_number": "+919800000000",
            "linkedin_profile": None, "location_city": None, "location_country": None}
    return SimpleNamespace(**{**base, **fields})


def test_only_work_place_and_language_and_never_who_they_are():
    user = _user(location_city="Bangalore", location_country="India", linkedin_profile={
        "name": "Asha Rao", "headline": "Product manager  at a fintech", "summary": "Long story",
        "work_experience": [{"title": "PM", "company": "PayCo", "dates": "2022 - present"},
                            {"title": "Analyst", "company": "BankCo", "dates": "2018 - 2022"}]})
    context = from_user(user, "Reply in Hindi")  # type: ignore[arg-type]
    assert context == UserMatchContext(work="Product manager at a fintech", current_role="PM at PayCo",
                                       lives_in="Bangalore, India", language="Reply in Hindi")
    text = context.text()
    assert "Asha" not in text and "example.com" not in text and "9800" not in text and "BankCo" not in text
    assert context.fields() == ["work", "current_role", "lives_in", "language"]


def test_a_job_not_dated_present_is_not_the_current_role_and_nothing_known_is_empty():
    user = _user(linkedin_profile={"work_experience": [{"title": "Engineer", "company": "OldCo", "dates": "2019"}]})
    assert from_user(user).current_role is None  # type: ignore[arg-type]
    empty = from_user(_user())  # type: ignore[arg-type]
    assert empty == UserMatchContext() and empty.text() == "" and empty.fields() == []


def test_long_values_are_clipped():
    context = from_user(_user(linkedin_profile={"headline": "x" * 500}))  # type: ignore[arg-type]
    assert context.work is not None and len(context.work) == 120


def test_current_jobs_are_read_in_linkedins_usual_forms_and_the_role_stays_short():
    for dates in ("2021 - Present", "2023-now", "Current", "since 2020 (ongoing)"):
        user = _user(linkedin_profile={"work_experience": [{"title": "Lead", "company": "Acme", "dates": dates}]})
        assert from_user(user).current_role == "Lead at Acme", dates  # type: ignore[arg-type]
    for dates in ("2019 - 2021", "Nowhere", None):
        user = _user(linkedin_profile={"work_experience": [{"title": "Lead", "company": "Acme", "dates": dates}]})
        assert from_user(user).current_role is None, dates  # type: ignore[arg-type]
    long = _user(linkedin_profile={"work_experience": [{"title": "t" * 100, "company": "c" * 100,
                                                        "dates": "present"}]})
    role = from_user(long).current_role  # type: ignore[arg-type]
    assert role is not None and len(role) == 120
