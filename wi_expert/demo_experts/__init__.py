"""A dummy expert for the user app's expert screens, end to end, before the
real experts are wired in (user request, 2026-12-14).

Everything here is mocked on purpose: one fictional expert, scripted replies
(no model call, no cost), booking with a demo payment (nothing is charged),
and the chat kept in this process's memory (it resets on a restart). The
routes are the shape the user app will keep: when the real experts arrive,
these handlers change to read expert_onboarding's profiles and expert_chats'
threads, and the front does not change.

Off unless DEMO_EXPERTS_ENABLED: then GET /api/experts is an empty list and
every other route 404s, so no real user meets a fake expert by accident.
"""
