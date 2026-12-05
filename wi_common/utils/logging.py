"""Re-export: the implementation is llm_gateway.logging_config (the lowest
layer, so the gateway logs exactly like every other service)."""
from llm_gateway.logging_config import JsonFormatter, configure_logging

__all__ = ["JsonFormatter", "configure_logging"]
