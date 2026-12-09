"""LLM and embedding calls for the twin training, through llm_gateway.

Mock mode (EXPERT_TWIN_MODE != "live", the default locally and in tests) uses
a deterministic 1536-dim feature-hash embedding and the fallback card, so the
engine works with no network. Live mode is the configured OpenAI model and
`text-embedding-3-small`; the gateway's 384-dim offline fallback is detected by
`retrieve` and simply means no search.
"""
import logging
import uuid

from llm_gateway.clients import LLMClient, build_client, get_embeddings
from llm_gateway.clients.embeddings import feature_hash_embedding
from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings as get_data_access_settings
from wi_web_service.config import get_settings

EMBEDDING_DIM = 1536
# Training calls (questions, answers, the test-set judge, the card). Reading a
# source uses EXPERT_TWIN_SOURCES so it doesn't eat the training cap (D27).
FEATURE = Feature.EXPERT_TWIN_TRAINING
EMBEDDING_BATCH = 64

logger = logging.getLogger("wi_web_service.twin_training.llm")


def chat_client(user_id: uuid.UUID, *, feature: Feature = FEATURE) -> LLMClient:
    """OpenAI: EXPERT_TWIN_MODEL (empty: EXPERT_LLM_MODEL), as the chat twin."""
    cfg = get_data_access_settings().llm
    app = get_settings().app
    usage = LLMUsage(feature, user_id)
    if cfg.provider == "openai":
        return build_client(cfg.provider, app.expert_twin_model_name(), cfg.api_key, cfg.base_url, usage=usage,
                            reasoning_effort=app.expert_llm_reasoning_effort or None)
    return build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url, usage=usage)


async def embed(text: str, user_id: uuid.UUID, *, feature: Feature = FEATURE) -> list[float]:
    """The query vector. Mock mode is local and deterministic; live mode asks
    the gateway (which may return its 384-dim fallback when there is no key)."""
    if not get_settings().app.expert_twin_live():
        return feature_hash_embedding(text, dim=EMBEDDING_DIM)
    cfg = get_data_access_settings().llm
    vectors, _model = await get_embeddings(
        [text], api_key=cfg.embedding_api_key, model=cfg.embedding_model, usage=LLMUsage(feature, user_id),
    )
    return vectors[0]


async def embed_many(texts: list[str], user_id: uuid.UUID, *, feature: Feature = FEATURE) -> list[list[float] | None]:
    """One vector per text, in order, in batches of 64.

    A failed batch leaves None in its positions: the caller saves the chunks of
    the other batches (and never loses the source's points). Mock mode is local
    and deterministic, one feature-hash vector per text.
    """
    if not get_settings().app.expert_twin_live():
        return [feature_hash_embedding(text, dim=EMBEDDING_DIM) for text in texts]
    cfg = get_data_access_settings().llm
    vectors: list[list[float] | None] = []
    for start in range(0, len(texts), EMBEDDING_BATCH):
        batch = texts[start:start + EMBEDDING_BATCH]
        try:
            found, _model = await get_embeddings(
                batch, api_key=cfg.embedding_api_key, model=cfg.embedding_model,
                usage=LLMUsage(feature, user_id),
            )
        except Exception as error:  # noqa: BLE001 - only this batch is lost; the source keeps its points
            logger.warning("twin training: embedding batch failed",
                           extra={"user_id": str(user_id), "error": type(error).__name__})
            vectors.extend([None] * len(batch))
            continue
        if len(found) != len(batch):
            logger.warning("twin training: embedding batch returned the wrong count",
                           extra={"user_id": str(user_id), "expected": len(batch), "got": len(found)})
            vectors.extend([None] * len(batch))
            continue
        vectors.extend(found)
    return vectors
