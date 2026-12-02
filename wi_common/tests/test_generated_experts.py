"""wi_common.experts.generated: reading a generated expert back from its
stored JSON, and falling back to the fixed pool for older rows."""
from types import SimpleNamespace

from wi_common.experts import generated as gen

DATA = {
    "name": "Rohan Mehta", "gender": "Man", "title": "Travel planner for Southeast Asia", "location": "Mumbai, India",
    "years": 11, "rating": 4.76, "reviews": 220, "consultations": 900, "currency": "₹", "price": 1800,
    "price_unit": "30-min call", "bio": "Plans trips.", "credentials": ["IATA certified"], "specialties": ["Thailand"],
    "why_trust": ["Planned 900+ trips"], "certificates": [{"name": "IATA Travel Professional", "issuer": "IATA", "year": 2016}],
    "linkedin_headline": "Travel planner", "linkedin_recommendations": 30,
    "testimonials": [{"author": "Asha P.", "context": "Honeymoon", "text": "Perfect trip."}],
    "languages": ["English", "Hindi"], "response_time": "within 2 hours", "repeat_clients": 60,
    "reason": "Plans Thailand trips for Indian travellers on a budget", "answer": "Here's how I'd plan your Thailand trip.",
}


def test_a_stored_expert_reads_back_with_its_profile_and_price():
    expert, profile = gen.resolve("gen-rohan-mehta", DATA)
    assert expert.name == "Rohan Mehta" and expert.first_name == "Rohan" and expert.price == "₹1,800"
    assert expert.rating == 4.8 and expert.sessions == 900 and expert.answer.startswith("Here's how")
    assert profile.certificates[0].issuer == "IATA" and profile.linkedin.connections == "500+"
    assert expert.avatar in gen.AVATARS["Man"]


def test_every_avatar_exists_and_women_get_a_womans_picture():
    from pathlib import Path

    static = Path(__file__).resolve().parents[2] / "wi_web_service" / "static" / "experts"
    assert all((static / f"{a}.png").exists() for pool in gen.AVATARS.values() for a in pool)
    assert {gen.pick_avatar(f"Name {i}", "Woman") for i in range(20)} <= {"priya-raman", "mei-lin"}


def test_the_same_name_always_gets_the_same_picture():
    assert gen.pick_avatar("Rohan Mehta", "Man") == gen.pick_avatar("Rohan Mehta", "Man")
    assert gen.parse({**DATA, "avatar": "mei-lin"}).avatar == "mei-lin"


def test_ids_are_slugs():
    assert gen.slug("Dr. Ananya  Rao") == "gen-dr-ananya-rao"


def test_older_rows_use_the_fixed_pool_and_unknown_ones_resolve_to_nothing():
    expert, profile = gen.for_record(SimpleNamespace(expert_id="priya-raman", expert_profile=None))
    assert expert.name == "Priya Raman" and expert.price == "$59" and profile is not None
    assert gen.for_card({"expert_id": "nobody"}) is None
    assert gen.resolve("x", {**DATA, "gender": "Robot"}) is None
    assert gen.for_card({"expert_id": "x", "profile": DATA}).name == "Rohan Mehta"
