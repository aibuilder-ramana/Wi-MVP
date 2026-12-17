"""wi-expert: the Expert server (martin-docs plan-expert-server).

Everything about experts - onboarding, the twin and its training, the
expert <-> user chat, Calendar and consultations - lives here.
wi-web-service's gate (wi_web_service/experts/gate/) forwards every expert
route here, and calls the /c/{token} lookup (links.py) and the /api/me
summary (summary.py) itself; the service-token and user-id door is auth.py.

Private: no public domain. Every route but /health needs X-Service-Token.
"""
