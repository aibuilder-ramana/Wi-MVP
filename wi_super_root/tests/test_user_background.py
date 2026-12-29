"""Their background for every question (owner, 2026-12-29: "every question
read your background - without it how will we define personalized
answers"): LinkedIn's work, education and skills and the "about me" they
approved in Claude or ChatGPT, short, never their name - in the agent's
prompt and the helpers, never in `profile` (which reaches web search)."""
import pytest
import pytest_asyncio

from wi_common.db.models import User, UserProfileImport
from wi_super_root.agent.memory import user_attributes
from wi_super_root.tests._pg import add_user, bound_database, needs_db

LINKEDIN = {
    "name": "Asha Rao", "headline": "Backend engineer",
    "work_experience": [{"title": "Senior engineer", "company": "Acme", "dates": "2021 - now"},
                        {"title": "Engineer", "company": "Beta"}],
    "education": [{"degree": "B.Tech", "school": "IIT Delhi"}],
    "skills": ["Python", "Kafka"], "summary": "Builds  AI systems.",
}


def test_the_background_is_short_lines_without_their_name():
    lines = user_attributes.background_lines(LINKEDIN, ["Has two kids. Wants to move into product."])
    assert lines == [
        "Work experience: Senior engineer at Acme (2021 - now)",
        "Work experience: Engineer at Beta",
        "Education: B.Tech, IIT Delhi",
        "Skills: Python, Kafka",
        "LinkedIn summary: Builds AI systems.",
        "About them (they approved it): Has two kids. Wants to move into product.",
    ]
    assert not any("Asha" in line for line in lines)


def test_the_background_stays_small():
    many = {"work_experience": [{"title": f"Role {i}", "company": "X"} for i in range(20)],
            "skills": [f"s{i}" for i in range(50)], "summary": "y" * 5000}
    lines = user_attributes.background_lines(many, ["z" * 5000, "w" * 5000])
    assert sum(len(x) for x in lines) <= user_attributes.BACKGROUND_MAX_CHARS
    assert sum(x.startswith("Work experience") for x in lines) == user_attributes.BACKGROUND_EXPERIENCE


def test_nothing_known_is_no_section():
    assert user_attributes.background_lines(None) == []
    assert user_attributes.background_section("") == ""
    assert "get_answer's details" in user_attributes.background_section("Skills: Python")


@pytest_asyncio.fixture
async def db():
    async with bound_database(User, UserProfileImport) as manager:
        yield manager


@needs_db
@pytest.mark.asyncio
async def test_it_is_read_for_every_message(db):
    user_id = await add_user(db, linkedin_profile=LINKEDIN)
    async with db.session() as session:
        session.add(UserProfileImport(user_id=user_id, source="claude", summary="Wants to move into product."))
    text = await user_attributes.background(user_id)
    assert "Senior engineer at Acme" in text and "Wants to move into product." in text
    # The identity line that reaches web search keeps only the headline.
    identity = await user_attributes.load(user_id, "Asia/Kolkata")
    assert "Acme" not in identity.text() and "Backend engineer" in identity.text()
