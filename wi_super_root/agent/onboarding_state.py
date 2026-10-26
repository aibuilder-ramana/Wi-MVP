"""The two onboarding_step values a User row can hold mid-WhatsApp-first-
onboarding - kept here, not in wi_data_access, since that package just
stores/reads a plain string column (User.onboarding_step) and has no
need to know this vocabulary. See onboarding.py's module docstring for
the full flow these two steps walk through.
"""

AWAITING_NAME = "AWAITING_NAME"
AWAITING_CONNECT_CHOICE = "AWAITING_CONNECT_CHOICE"
