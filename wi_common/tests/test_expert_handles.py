"""Pure public-handle rules shared by onboarding, routing and migration."""
from wi_common.expert_handles import (
    base_handle,
    handle_candidates,
    handle_from_route_segment,
    is_valid_handle,
    public_profile_path,
)


def test_names_and_collisions_use_the_one_handle_convention():
    assert base_handle("Ramana", "Satyavarapu") == "ramana-satyavarapu"
    candidates = handle_candidates("ramana-satyavarapu")
    assert [next(candidates) for _ in range(4)] == [
        "ramana-satyavarapu", "ramana-satyavarapu-2",
        "ramana-satyavarapu-3", "ramana-satyavarapu-4",
    ]
    assert next(handle_candidates("admin")) == "admin-2"
    assert next(handle_candidates("support")) == "support-2"
    assert next(handle_candidates("wi")) == "wi-2"
    long = handle_candidates("a" * 80)
    assert next(long) == "a" * 80 and next(long) == "a" * 78 + "-2"   # shortened only for the suffix


def test_reservations_are_exact_and_uuid_shaped_handles_are_skipped():
    assert not is_valid_handle("support")
    assert is_valid_handle("support-team")
    assert not is_valid_handle("0b6f5a8e-1d2c-4f3a-9a7e-3c1d2b4a5f60")
    assert next(handle_candidates("0b6f5a8e-1d2c-4f3a-9a7e-3c1d2b4a5f60")).endswith("-2")


def test_browser_paths_have_one_at_sign_and_normalize_case_on_input():
    assert public_profile_path("ramana-satyavarapu") == "/experts/@ramana-satyavarapu"
    assert handle_from_route_segment("@Ramana-Satyavarapu") == "ramana-satyavarapu"
    assert handle_from_route_segment("@@ramana-satyavarapu") is None
    assert handle_from_route_segment("@admin") is None
    assert handle_from_route_segment("ramana-satyavarapu") is None


def test_one_trailing_slash_is_accepted_nothing_more():
    assert handle_from_route_segment("@ramana-satyavarapu/") == "ramana-satyavarapu"
    assert handle_from_route_segment("@ramana-satyavarapu//") is None
    assert handle_from_route_segment("@ramana-satyavarapu/chat") is None
