"""wi-expert: the Expert server (martin-docs plan-expert-server).

Everything about experts - onboarding, the twin and its training, the
expert <-> user chat, Calendar and consultations - will live here (S03). Until
then this is the skeleton wi-web-service's gate (wi_web_service/expert_gate/)
forwards to once EXPERT_SERVER_ENABLED is on: /health, the service-token and
user-id door (auth.py) and the /c/{token} lookup as a stub.

Private: no public domain. Every route but /health needs X-Service-Token.
"""
