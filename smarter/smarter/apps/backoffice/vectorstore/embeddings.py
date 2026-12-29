"""
Create the embeddings model of a vectorstore, which turns its documents and queries into vectors.

:class:`~smarter.apps.backoffice.vectorstore.service.VectorstoreService` calls :func:`get_embeddings` when it first
loads or searches a vectorstore.
"""

from langchain_core.embeddings import Embeddings
from langchain_openai import OpenAIEmbeddings
from pydantic import SecretStr

from smarter.apps.backoffice.provider.egress import provider_http_client
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib.typing import SmarterDictType

from .models import VectorstoreMeta

OPENAI_PROVIDER = "openai"
"""The name of the OpenAI Provider, in lowercase."""


def get_embeddings(vectorstore: VectorstoreMeta) -> Embeddings:
    """
    Create the embeddings model of a vectorstore: a LangChain client of an OpenAI-compatible embeddings API.

    It uses the base url and api key of the vectorstore's embeddings Provider, so any provider with an OpenAI-compatible
    embeddings endpoint works, including an LLMHost that serves an embeddings model, registered as a Provider.

    :param vectorstore: The vectorstore.
    :returns: The embeddings model.
    :raises SmarterConfigurationError: If the vectorstore has no embeddings Provider or model, or the Provider has no
        api key.
    """
    provider = vectorstore.embeddings_provider
    if provider is None or not vectorstore.embeddings_model:
        raise SmarterConfigurationError(f"Vectorstore {vectorstore.name} has no embeddings provider or model.")
    api_key = provider.api_key.get_secret() if provider.api_key else None  # type: ignore[union-attr]
    if not api_key:
        raise SmarterConfigurationError(f"Provider {provider.name} has no API key.")
    embeddings_spec = (vectorstore.spec or {}).get("embeddings") or {}
    kwargs: SmarterDictType = {
        "model": vectorstore.embeddings_model,
        "api_key": SecretStr(api_key),
        "chunk_size": embeddings_spec.get("batchSize") or 64,
        # tiktoken's token counting is only right for OpenAI's own models.
        "check_embedding_ctx_length": provider.name.lower() == OPENAI_PROVIDER,
        # a custom Provider's host is called through the tool worker (ADR-038): see smarter.apps.backoffice.provider.egress.
        "http_client": provider_http_client(),
    }
    if provider.base_url:
        kwargs["base_url"] = provider.base_url
    if embeddings_spec.get("dimensions"):
        kwargs["dimensions"] = embeddings_spec["dimensions"]
    return OpenAIEmbeddings(**kwargs)


__all__ = ["get_embeddings"]
