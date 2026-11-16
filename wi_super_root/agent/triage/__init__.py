"""Email triage: ignore / notify / respond for each received email.

    classify.py   one LLM call per email (prompt vendored from LangChain's
                  Executive AI Assistant, agent/vendor/executive_ai_assistant)
    consumer.py   reads ingestion-events, stores the decision
    store.py      email_triage rows: ids + decision only, 14-day retention
"""
