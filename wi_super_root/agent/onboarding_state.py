"""The one onboarding_step value a User row can hold mid-WhatsApp-first-
onboarding - kept here, not in wi_data_access, since that package just
stores/reads a plain string column (User.onboarding_step) and has no
need to know this vocabulary. See onboarding.py's module docstring for
the full flow.

Before this step, there is no User row at all - consent to sign up
happens first (presignup_graph.py), entirely via conversation memory,
with nothing written to the database until the user actually agrees.
"""

AWAITING_CONNECT_CHOICE = "AWAITING_CONNECT_CHOICE"
