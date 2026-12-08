"""LLM and embedding calls for the twin training, through llm_gateway.

Mock mode (EXPERT_TWIN_MODE != "live", the default locally and in tests) uses
a deterministic 1536-dim feature-hash embedding and the fallback card, so the
engine works with no network. Live mode is the configured OpenAI model and
`text-embedding-3-small`; the gateway's 384-dim offline fallback is detected by
`retrieve` and simply means no search.
"""
import uuid

from llm_gateway.clients import LLMClient, build_client, get_embeddings
from llm_gateway.clients.embeddings import feature_hash_embedding
from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings as get_data_access_settings
from wi_web_service.config import get_settings

EMBEDDING_DIM = 1536
# X04/A8 will give the training its own budget; until then its calls ride on
# the same feature as the chat twin, so every token is still counted.
FEATURE = Feature.EXPERT_TWIN_TRAINING


def chat_client(user_id: uuid.UUID) -> LLMClient:
    """OpenAI: EXPERT_TWIN_MODEL (empty: EXPERT_LLM_MODEL), as the chat twin."""
    cfg = get_data_access_settings().llm
    app = get_settings().app
    usage = LLMUsage(FEATURE, user_id)
    if cfg.provider == "openai":
        return build_client(cfg.provider, app.expert_twin_model_name(), cfg.api_key, cfg.base_url, usage=usage,
                            reasoning_effort=app.expert_llm_reasoning_effort or None)
    return build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url, usage=usage)


async def embed(text: str, user_id: uuid.UUID) -> list[float]:
    """The query vector. Mock mode is local and deterministic; live mode asks
    the gateway (which may return its 384-dim fallback when there is no key)."""
    if not get_settings().app.expert_twin_live():
        return feature_hash_embedding(text, dim=EMBEDDING_DIM)
    cfg = get_data_access_settings().llm
    vectors, _model = await get_embeddings(
        [text], api_key=cfg.embedding_api_key, model=cfg.embedding_model, usage=LLMUsage(FEATURE, user_id),
    )
    return vectors[0]
