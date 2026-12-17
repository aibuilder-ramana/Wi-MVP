"""The expert gate: where wi-web-service forwards the expert routes to wi-expert
(martin-docs plan-expert-server). table.py says which routes, proxy.py
forwards them, links.py is GET /c/{token} (the lookup is wi-expert's; the
session is issued here) and summary.py is GET /api/me's `expert`."""
from wi_web_service.experts.gate.proxy import close_client, install_gate, use_client

__all__ = ["close_client", "install_gate", "use_client"]
