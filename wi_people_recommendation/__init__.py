"""People-recommendation pipelines: circle/ (your real contacts, see
circle/__init__.py) and social/ (new people outside your network, see
social/__init__.py) - two independent pipelines. Previously
wi_super_root/people/, pulled out as its own top-level package (2026-10)
so wi_super_root can contain only the LangGraph agent - the agent's
people_tool.py imports this package the same way it imports any other
external dependency. Neither circle nor social imports the other or
shares steps/state; this package root has no code of its own.
"""
