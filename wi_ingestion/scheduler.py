"""Railway Cron's wi-ingestion-cron service is configured (in Railway's own
dashboard, not in this repo) to run `python -m wi_ingestion.scheduler`
directly. The real implementation moved to orchestration/scheduler.py - this
file exists only so that external, out-of-repo configuration keeps working.
Update Railway's cron start command to
`python -m wi_ingestion.orchestration.scheduler`, then delete this file.
"""
import runpy

if __name__ == "__main__":
    runpy.run_module("wi_ingestion.orchestration.scheduler", run_name="__main__")
