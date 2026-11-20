"""wi_nudges' own tunables (worker cadence, retry schedule, templates).
The capability/delivery feature flags live in wi_common's
FeatureFlags (shared by the agent service and the worker); these are
operational knobs only the nudges code reads, all overridable via NUDGES_*.
"""
from functools import lru_cache
from typing import List

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class NudgesConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NUDGES_", env_file=".env", extra="ignore")

    poll_interval_seconds: float = Field(default=20.0, gt=0)

    # --- Google Cloud Tasks (cloud_tasks.py, scheduling.py) --------------
    # With all four set, each reminder gets a Cloud Task at its exact fire
    # time that calls wi-super-root's /internal/nudges/fire, and Cloud
    # Scheduler calls /internal/nudges/reconcile every minute; the worker
    # sends no reminders. Without them the worker polls every
    # poll_interval_seconds (local development, or the fallback).
    # Comma-separated, one queue per region: every task is created in each.
    cloud_tasks_queue: str = Field(default="")             # projects/<p>/locations/<l>/queues/<q>[,...]
    cloud_tasks_fire_url: str = Field(default="")          # https://<super-root>/internal/nudges/fire
    cloud_tasks_invoker: str = Field(default="")           # service account Cloud Tasks signs as
    cloud_tasks_credentials: SecretStr = Field(default=SecretStr(""))  # that account's JSON key
    # Reconcile (Cloud Scheduler) re-creates a task for a reminder overdue by
    # more than this that nobody is sending - its own task was lost.
    sweep_grace_seconds: float = Field(default=90.0, ge=0)

    @property
    def cloud_tasks_reconcile_url(self) -> str:
        """Where Cloud Scheduler calls reconcile: next to the fire URL."""
        return self.cloud_tasks_fire_url.rsplit("/", 1)[0] + "/reconcile" if self.cloud_tasks_fire_url else ""

    @property
    def cloud_tasks_enabled(self) -> bool:
        return all((self.cloud_tasks_queue, self.cloud_tasks_fire_url, self.cloud_tasks_invoker,
                    self.cloud_tasks_credentials.get_secret_value()))
    # Reminders are on for every allowlisted user unless they said "stop
    # messaging me" (opted_out_at). False restores explicit opt-in: nothing
    # proactive until they create a reminder or say "turn reminders on".
    default_opt_in: bool = Field(default=True)
    claim_batch_size: int = Field(default=25, ge=1)
    # Sends in flight at once within a batch. Meta allows far more per
    # second per number; sequential sends made 100 reminders due together
    # take minutes at realistic API latency.
    send_concurrency: int = Field(default=8, ge=1, le=32)
    # How long a claimed occurrence is held before the reaper may take it
    # back - comfortably longer than one send (20s HTTP timeout).
    lease_seconds: int = Field(default=90, ge=30)
    # Backoff before each retry of a retryable rejection, from the first
    # failure on; once exhausted the occurrence is flagged not_delivered.
    retry_backoff_seconds: list[int] = Field(default=[60, 300, 900])
    # A session (free-form) send is only attempted if the 24h window has
    # at least this much time left.
    window_hours: float = Field(default=24.0)
    window_margin_minutes: int = Field(default=5, ge=0)
    # Approved templates (outside-window sends). Until templates are
    # approved, an outside-window reminder is flagged not_delivered
    # (reason template_unavailable) instead of being attempted.
    templates_approved: bool = Field(default=False)
    # Scheduled tasks (kind "task"): at the time, the worker asks
    # wi-super-root to run the agent with the task's text and send the
    # answer. Kept under lease_seconds so a slow run is never re-claimed.
    super_root_url: str = Field(default="http://wi-super-root.railway.internal:8000")
    agent_task_timeout_seconds: float = Field(default=75.0, gt=0)
    template_todo: str = Field(default="wi_nudge_todo_v1")
    template_event: str = Field(default="wi_nudge_event_v1")
    template_language: str = Field(default="en")
    # On resuming after a delivery pause, reminders more than this overdue
    # are still sent once, labelled with their original time.
    late_label_after_minutes: int = Field(default=120, ge=1)
    undo_window_hours: int = Field(default=24, ge=1)
    max_refires: int = Field(default=5, ge=1)
    confirmation_ttl_minutes: int = Field(default=30, ge=1)
    snapshot_ttl_hours: int = Field(default=24, ge=1)
    focus_ttl_minutes: int = Field(default=30, ge=1)
    inbound_reclaim_seconds: int = Field(default=120, ge=10)

    # --- Phase 2.a: deadline suggestions (see wi_consumers/wi_nudges/deadlines/)
    # How long a question stays answerable. The pending action expires with
    # it, so a typed yes and a button tap stop working together.
    deadline_suggestion_ttl_hours: float = Field(default=24.0, gt=0)
    deadline_daily_cap: int = Field(default=1, ge=1)
    # A question is never sent while the user is mid-conversation: it waits until this long
    # after their last message to Wi (an agent turn takes seconds; people answer in under a minute).
    deadline_conversation_idle_seconds: int = Field(default=240, ge=0)
    # Questions go out as soon as the email is processed, at any hour (the defaults below are the whole
    # day). Set these (NUDGES_DEADLINE_SEND_START_HOUR / _END_HOUR, and the _UNCONFIRMED_TZ_ pair for a time
    # zone guessed from the user's Calendar) to bring a send window back.
    deadline_unconfirmed_tz_start_hour: int = Field(default=0, ge=0, le=23)
    deadline_unconfirmed_tz_end_hour: int = Field(default=24, ge=1, le=24)
    # Local hours (start inclusive, end exclusive) in which a question may be sent.
    deadline_send_start_hour: int = Field(default=0, ge=0, le=23)
    deadline_send_end_hour: int = Field(default=24, ge=1, le=24)
    deadline_remind_hour: int = Field(default=9, ge=0, le=23)
    deadline_evening_hour: int = Field(default=18, ge=0, le=23)
    deadline_evening_lead_minutes: int = Field(default=30, ge=0)
    deadline_min_lead_minutes: int = Field(default=15, ge=0)
    deadline_max_email_age_days: int = Field(default=7, ge=1)
    deadline_max_horizon_days: int = Field(default=120, ge=1)
    # Act-now events (due today, overdue, failed payment): how old the email may be, and how far
    # past its stated due date an overdue notice may still be worth a nudge.
    urgent_max_email_age_days: int = Field(default=3, ge=1)
    overdue_max_days: int = Field(default=365, ge=1)
    urgent_dedupe_days: int = Field(default=14, ge=1)
    # A model call that outlives this raises, so the consumer's own retry /
    # dead-letter path applies instead of stalling the partition.
    deadline_extractor_timeout_seconds: float = Field(default=20.0, gt=0)
    deadline_lease_seconds: int = Field(default=90, ge=30)
    deadline_retry_backoff_seconds: list[int] = Field(default=[60, 300, 900])
    deadline_retention_days: int = Field(default=90, ge=1)
    deadline_suppressed_retention_days: int = Field(default=30, ge=1)
    # Separate from the Phase 1 reminder templates and their approval switch.
    deadline_templates_approved: bool = Field(default=False)
    template_deadline_suggestion: str = Field(default="wi_deadline_suggestion_v1")

    # --- Phase 2.b: commitments from sent email (see wi_consumers/wi_nudges/commitments/)
    commitment_daily_cap: int = Field(default=1, ge=1)             # per type, per local day
    commitment_max_age_days: int = Field(default=3, ge=1)          # a promise ages faster than a bill
    commitment_horizon_days: int = Field(default=45, ge=1)
    commitment_templates_approved: bool = Field(default=False)
    template_commitment_suggestion: str = Field(default="wi_commitment_suggestion_v1")
    template_commitment_generic: str = Field(default="wi_commitment_generic_v1")


@lru_cache
def get_config() -> NudgesConfig:
    return NudgesConfig()
