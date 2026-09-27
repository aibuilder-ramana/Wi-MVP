from . import dedup_patch
from .service import GraphService, get_graph_service

dedup_patch.apply()

__all__ = ["GraphService", "get_graph_service"]
