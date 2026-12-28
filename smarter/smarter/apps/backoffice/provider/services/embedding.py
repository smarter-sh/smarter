"""
The embedding service of a Provider's model: texts in, one vector per text out, through LangChain.

An embedding is a vector of numbers that represents a text's meaning, so that texts with similar meanings have vectors
that are close together.

- :class:`SmarterEmbeddingServiceInterface` is what every service offers: ``embed_documents()``, with the API key of the
  model's Provider, which is read from its Secret when the service is built.
- :class:`SmarterOpenAICompatibleEmbeddingService` implements it with LangChain's ``OpenAIEmbeddings``.
- :func:`get_embedding_service` returns the service of a model.

A Vectorstore embeds its documents through :mod:`smarter.apps.backoffice.vectorstore.embeddings`, and a guardrail its
texts through :mod:`smarter.apps.backoffice.provider.services.semantic`.

.. code-block:: python

    service = get_embedding_service(provider_model)
    vectors = service.embed_documents(["What is SAM?", "How do I deploy?"])
    len(vectors)  # 2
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
        """
        Return the API key of the model's Provider, which was read when the service was built.

        :returns: The key, wrapped so that printing it shows asterisks, or None if the Provider's Secret has no value.
        """
        return self._api_key

    @property
    def EmbeddingsClass(self) -> Type[Embeddings]:
        """
        Return the LangChain class that embeds the texts, which the subclass sets.

        :returns: The class, e.g. ``OpenAIEmbeddings``.
        """
        return self._EmbeddingsClass

    @property
    def embeddings(self) -> Embeddings:
        """
        Return the LangChain object that embeds the texts.

        A subclass must override it.

        :returns: Nothing, since this one always raises an exception.
        :raises NotImplementedError: Always.
        """
        raise NotImplementedError("The 'embeddings' property must be implemented by subclasses.")

    @abstractmethod
    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        """
        Return the embedding vector of each text.

        A subclass must override it.

        :param texts: The texts to embed.
        :returns: One vector per text, in the same order.
        :raises NotImplementedError: Always, in this class.
        """
        raise NotImplementedError("The 'embed' method must be implemented by subclasses.")


class SmarterOpenAICompatibleEmbeddingService(SmarterEmbeddingServiceInterface):
    """
    An embedding service that calls OpenAI's embeddings api, with LangChain's ``OpenAIEmbeddings``.

    Only the Provider's API key is passed to ``OpenAIEmbeddings``, so it uses LangChain's own default url and model
    rather than the Provider's.

    :param provider_model: The model, whose Provider's API key Secret the service reads.
    :raises SmarterValueError: If it isn't a ProviderModel, or its Provider's API key isn't a Secret.
    """

    _embeddings: Optional[OpenAIEmbeddings] = None

    def __init__(self, provider_model: ProviderModel):
        super().__init__(provider_model)
        self._EmbeddingsClass = OpenAIEmbeddings

    @property
    def embeddings(self) -> OpenAIEmbeddings:
        """
        Return the ``OpenAIEmbeddings`` that embeds the texts, which is built at the first use and then kept.

        :returns: The LangChain object.
        """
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
