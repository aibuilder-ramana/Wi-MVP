"""Re-export: the implementation is llm_gateway.observability (the lowest
layer, so llm-gateway can use it too)."""
from llm_gateway.observability import init_error_tracking

__all__ = ["init_error_tracking"]
