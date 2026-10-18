"""The new LangGraph-based agent path - see docs/LANGGRAPH_AGENT_PLAN.md
for the full design. Gated behind wi_data_access.config.FeatureFlags.
langgraph_agent_enabled; runs alongside, never replacing, the existing
answer_pipeline._answer_and_reply flow until proven via direct-script
testing (wi_answer_query/wi_rag_testing/real_user_data/test_agent.py) and a phased rollout.
"""
