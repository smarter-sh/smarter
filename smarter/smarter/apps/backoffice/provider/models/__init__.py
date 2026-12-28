"""
The database models of Providers: the LLM vendors' apis that answer prompts, and their models.

A :class:`Provider` is an LLM vendor's api that Smarter sends prompts to, e.g. OpenAI's, Anthropic's, or a
self-hosted model's behind an OpenAI-compatible server. It is a SAM resource, declared by a ``Provider`` manifest and
owned by a user, and it holds what the harness needs to reach it: its base url, the Secret that holds its API key,
and the api that it speaks (:class:`ProviderApis`, ADR-045), plus the vendor's contact details and terms.

A Provider is checked before LLMClients may use it. :class:`ProviderVerification` records each check of the Provider
(:class:`ProviderVerificationTypes`: that its api answers, that its urls and emails work, that its terms were
accepted), and :class:`ProviderModel` lists the models that it offers, each with what it supports and its own
capability checks (:class:`ProviderModelVerification`). The checks run in a Celery task, and :class:`ProviderStatus`
is where the Provider stands.

The names below are exported here, and are always imported from this package. Each model has a module of its own, and
the cached lookups are in :mod:`smarter.apps.backoffice.provider.models.utils`.
"""

from .provider import Provider, ProviderApis, ProviderStatus
from .provider_model import ProviderModel
from .provider_model_verification import (
    ProviderModelVerification,
    ProviderModelVerificationTypes,
)
from .provider_verification import ProviderVerification, ProviderVerificationTypes
from .utils import (
    ProviderModelTypedDict,
    get_cached_active_provider_for_user,
    get_model_for_provider,
    get_models_for_provider,
    get_provider,
    get_providers,
)

__all__ = [
    "Provider",
    "ProviderApis",
    "ProviderModel",
    "ProviderModelTypedDict",
    "ProviderModelVerification",
    "ProviderModelVerificationTypes",
    "ProviderStatus",
    "ProviderVerification",
    "ProviderVerificationTypes",
    "get_cached_active_provider_for_user",
    "get_model_for_provider",
    "get_models_for_provider",
    "get_provider",
    "get_providers",
]
