"""Live OpenTelemetry instruments for Nudges (metrics.py is the separate
database report). Labels are bounded, code-defined values - never a user
id or reminder text."""
from wi_common.telemetry import get_meter

_meter = get_meter("wi.nudges")

sends = _meter.create_counter(
    "wi.nudges.sends", unit="{send}", description="Reminder send outcomes: sent, retried, not_delivered, unrecorded",
)
lateness = _meter.create_histogram(
    "wi.nudges.lateness", unit="s", description="How long after its scheduled time a reminder was picked up",
)
intake = _meter.create_counter(
    "wi.nudges.intake", unit="{email}", description="Email intake outcomes, by kind (deadline, commitment)",
)
schedules = _meter.create_counter(
    "wi.nudges.schedules", unit="{task}", description="Cloud Tasks created for reminders: scheduled, exists, failed",
)
fires = _meter.create_counter(
    "wi.nudges.fires", unit="{call}", description="Cloud Tasks fire calls: sent, not_due, paused, failed, ...",
)
deletes = _meter.create_counter(
    "wi.nudges.task_deletes", unit="{task}", description="Outdated Cloud Tasks deleted: deleted, gone, failed",
)
reconciles = _meter.create_counter(
    "wi.nudges.reconciles", unit="{run}", description="Reconcile runs (the worker's upkeep, every minute)",
)
reconciled = _meter.create_counter(
    "wi.nudges.reconciled", unit="{task}", description="Tasks the reconcile job had to make: missing, overdue",
)
