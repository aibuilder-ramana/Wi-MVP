# Executive AI Assistant (vendored in part)

- Source: https://github.com/langchain-ai/executive-ai-assistant
- Commit: 758db71 (2026-02-27)
- Licence: MIT (see LICENSE in this folder)

## What was taken

- `triage.py` here is adapted from `eaia/main/triage.py` (the triage prompt)
  and `eaia/schemas.py` (`RespondTo`), with the default rule lists modelled
  on `eaia/main/config.yaml`'s `triage_no` / `triage_notify` / `triage_email`.

## What changed

- The four outcomes (`no`, `email`, `notify`, `question`) became three
  (`ignore`, `respond`, `notify`). `question` was a step of their agent
  inbox, which Wi does not have.
- Added an `urgent` flag (needs attention today), used by Wi's briefing.
- Dropped the `logic` free-text field: Wi stores nothing written about an
  email's content.
- The rules are written for any Wi user instead of one named person; the
  user's own rules can be added later through per-user preferences.
- No few-shot store, no LangChain model: Wi calls its own LLM gateway
  (daily budget, JSON output) - see `wi_super_root/agent/triage/classify.py`.
- Not taken: Gmail access (it needs `gmail.modify`, Wi has read + send
  only), the cron poller, the Agent Inbox approval flow.
