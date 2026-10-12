"""DemoConfig - moved out of wi_super_root/config/__init__.py 2026-10-12,
alongside every other demo-account-specific file. wi_super_root.config's
own Settings still has a `demo: DemoConfig` field, just sourced from here
now - see that module for why (DemoConfig's env vars are read exactly
the same way, nothing about deployment/env-var names changed).

_ENV_FILE is computed independently here, not imported from
wi_super_root.config, to avoid a real circular import (that module would
need to import DemoConfig from here, and this module importing anything
back from it while it's still mid-initialization is fragile) - same
".env at the repo root" value either way, just one parents[] level
deeper to account for this file's extra nesting under demo/.
"""
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class DemoConfig(BaseSettings):
    """Controls how a demo account's people-recommendation addendum
    (wi_super_root/expertise/) is produced - see
    demo/wi_super_root_demo/expertise/demo_mock.py's module docstring for
    the full reasoning. Only affects accounts whose active GoogleConnection
    has is_demo=True; a real connected account is never touched by this.
    """

    model_config = SettingsConfigDict(env_prefix="DEMO_", env_file=_ENV_FILE, extra="ignore")

    # "persisted": run the real recommendation pipeline (expertise/steps)
    #   against real Expertise* rows seeded for that demo user - use once
    #   a demo account has been seeded with a synthetic expertise dataset.
    # "improvised": no expertise data needed - an LLM writes a
    #   recommendation on the fly, constrained to roster_user_id's
    #   ExpertisePerson rows, cached by cosine similarity for consistency.
    # "off": today's default - no addendum for a demo account either.
    recommendation_mode: str = Field(default="off")

    # The one real User row whose ExpertisePerson rows make up the fixed,
    # shared "who's allowed to be recommended" roster for "improvised"
    # mode - not a real person's own network, just a small hand-curated
    # cast every demo login draws from, so the same names recur
    # consistently across different investors' sessions instead of each
    # session's LLM calls inventing their own.
    roster_user_id: str = Field(default="")

    # Cosine similarity above which an incoming question reuses a cached
    # answer instead of generating a new one - see demo_mock.py.
    cache_similarity_threshold: float = Field(default=0.85, ge=0.0, le=1.0)

    # The one account whose real Expertise* rows (2000+ people, real
    # claims/evidence) EVERY demo-flagged account's recommendation
    # addendum should read from - a shared view, not "persisted" mode's
    # per-demo-user seeded copy, since only this one account actually has
    # real data today. Decoupled from recommendation_mode/"improvised" on
    # purpose: a demo account's MAIN answer can stay LLM-improvised (see
    # demo_mock.get_mock_answer) while its people-recommendation still
    # runs the real classify/resolve/retrieve/rerank pipeline against real
    # data - "who to ask" should never be weaker than what the underlying
    # network actually supports just because the main answer is a mock.
    # Empty falls back to recommendation_mode's existing behavior.
    expertise_template_user_id: str = Field(default="")
