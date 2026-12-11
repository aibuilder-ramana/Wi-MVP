"""The expert gate: where wi-web-service forwards the expert routes to wi-expert
(martin-docs plan-expert-server). table.py says which routes, proxy.py
forwards them, links.py is the /c/{token} lookup."""
from .proxy import close_client, gate_enabled, install_gate, use_client

__all__ = ["close_client", "gate_enabled", "install_gate", "use_client"]
