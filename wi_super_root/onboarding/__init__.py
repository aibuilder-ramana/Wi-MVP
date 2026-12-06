"""WhatsApp-first signup: a brand-new number gets a Wi account from its
first message, no website needed (signup.py). Plain code, no model."""
from wi_super_root.onboarding.signup import WELCOME_BUTTON_QUERIES, Signup, sign_up

__all__ = ["WELCOME_BUTTON_QUERIES", "Signup", "sign_up"]
