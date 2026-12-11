"""The expert's twin engine v2 (X03): the profile card, retrieval, and the
context the twin gets in the chat when EXPERT_TWIN_TRAINING_ENABLED is on.

Nothing here is shared between experts: every query filters by expert_id, and
the card and the embeddings belong to one expert (D25). The model and embedding
calls go through llm_gateway, so the daily budget still applies.
"""
from .llm import EMBEDDING_DIM

__all__ = ["EMBEDDING_DIM"]
