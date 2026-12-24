"""
The embedding service of a Provider's model: texts in, one vector per text out, through LangChain.

:class:`SmarterEmbeddingServiceInterface` is what a service offers: :meth:`embed_documents`, with the api key of the
model's Provider, read from its Secret when the service is built.
:class:`SmarterOpenAICompatibleEmbeddingService` implements it with LangChain's ``OpenAIEmbeddings``, for any
Provider with OpenAI's embeddings endpoint, and :func:`get_embedding_service` returns one for a model. A vectorstore embeds its documents through :mod:`smarter.apps.backoffice.vectorstore.embeddings`, and a
guardrail its texts through :mod:`smarter.apps.backoffice.provider.services.semantic`.
"""

from abc import ABC, abstractmethod
from typing import List, Optional, Type

from langchain_core.embeddings import Embeddings
from langchain_openai import OpenAIEmbeddings
from pydantic import SecretStr

from smarter.apps.backoffice.provider.models import ProviderModel
from smarter.apps.core.secret.models import Secret
from smarter.common.exceptions import SmarterValueError
from smarter.common.mixins import SmarterHelperMixin


class SmarterEmbeddingServiceInterface(ABC, SmarterHelperMixin):
    """
    The interface of an embedding service, built for one Provider model, with its Provider's api key.

    :param provider_model: The model, whose Provider's api key Secret the service reads.
    :raises SmarterValueError: If it isn't a ProviderModel, or its Provider's api key isn't a Secret.
    """

    #: The concrete Embeddings class of a subclass, which sets it. Embeddings itself is abstract.
    _EmbeddingsClass: Type[Embeddings]
    _embeddings: Optional[Embeddings] = None
    _api_key: Optional[SecretStr] = None

    def __init__(self, provider_model: ProviderModel):
        super().__init__()
        self.provider_model = provider_model
        if not isinstance(provider_model, ProviderModel):
            raise SmarterValueError("provider_model must be an instance of ProviderModel")
        if not isinstance(provider_model.provider.api_key, Secret):
            raise SmarterValueError("provider_model.provider.api_key must be an instance of Secret")
        api_key_value = provider_model.provider.api_key.get_secret()
        if api_key_value is not None:
            self._api_key = SecretStr(api_key_value)

    @property
    def api_key(self) -> Optional[SecretStr]:
        """Get the API key for the embedding service."""
        return self._api_key

    @property
    def EmbeddingsClass(self) -> Type[Embeddings]:
        """Get the Embeddings class to use for this service."""
        return self._EmbeddingsClass

    @property
    def embeddings(self) -> Embeddings:
        """Get the OpenAI embeddings instance."""
        raise NotImplementedError("The 'embeddings' property must be implemented by subclasses.")

    @abstractmethod
    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        """Generate embeddings for a list of texts."""
        raise NotImplementedError("The 'embed' method must be implemented by subclasses.")


class SmarterOpenAICompatibleEmbeddingService(SmarterEmbeddingServiceInterface):
    """An embedding service of OpenAI's embeddings api, with LangChain's ``OpenAIEmbeddings``."""

    _embeddings: Optional[OpenAIEmbeddings] = None

    def __init__(self, provider_model: ProviderModel):
        super().__init__(provider_model)
        self._EmbeddingsClass = OpenAIEmbeddings

    @property
    def embeddings(self) -> OpenAIEmbeddings:
        """Get the OpenAI embeddings."""
        if self._embeddings is None:
            # validated from its alias, api_key, as the constructor would: pydantic.mypy types the constructor by
            # field name (openai_api_key) and pyright by alias, so a keyword argument satisfies only one of them.
            self._embeddings = OpenAIEmbeddings.model_validate({"api_key": self.api_key})
        return self._embeddings

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        """
        Embed texts with the OpenAI embeddings api, which makes a network call to the provider.

        :param texts: The texts to embed.
        :returns: One embedding vector per text, in order.
        """
        return self.embeddings.embed_documents(texts)


def get_embedding_service(provider_model: ProviderModel) -> SmarterEmbeddingServiceInterface:
    """
    Return the embedding service of a Provider's model.

    :param provider_model: The model, whose Provider's api key the service uses.
    :returns: An OpenAI-compatible embedding service, the only kind that Smarter has.
    """
    service = SmarterOpenAICompatibleEmbeddingService(provider_model)
    return service


__all__ = [
    "SmarterEmbeddingServiceInterface",
    "SmarterOpenAICompatibleEmbeddingService",
    "get_embedding_service",
]
