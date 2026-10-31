"""Railway Cron's wi-producer-cron service is configured (in Railway's own
dashboard, not in this repo) to run `python -m wi_producer.scheduler`
directly. The real implementation has moved twice now - orchestration/
scheduler.py, then sync/scheduler.py (2026-10-21, when orchestration/ and
sync/ingest/ were flattened into sync/ directly) - this file exists only
so that external, out-of-repo configuration keeps working. Update
Railway's cron start command to `python -m wi_producer.sync.scheduler`,
then delete this file.
"""
import runpy

if __name__ == "__main__":
    runpy.run_module("wi_producer.sync.scheduler", run_name="__main__")
