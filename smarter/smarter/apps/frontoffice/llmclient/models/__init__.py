"""
The models of the llmclient app, and the cached lookup of the LLMClient that serves a request.

- :class:`LLMClient` is the resource itself.
- :class:`LLMClientPlugin`, :class:`LLMClientExtensions`, :class:`LLMClientMCPClients`, :class:`LLMClientVectorsearches`
  and :class:`LLMClientAgent` link it to its tools, :class:`LLMClientGuardrails` to its guardrails, and
  :class:`LLMClientAPIKey` to its API key.
- :class:`LLMClientRequests` records the requests to its prompt API.
- :class:`LLMClientHelper`, which isn't a model, resolves a request to an LLMClient.
"""

from .llmclient import LLMClient, validate_provider
from .llmclient_agent import LLMClientAgent
from .llmclient_api_key import LLMClientAPIKey
from .llmclient_extension import LLMClientExtensions
from .llmclient_guardrail import LLMClientGuardrails
from .llmclient_helper import LLMClientHelper
from .llmclient_mcpclient import LLMClientMCPClients
from .llmclient_plugin import LLMClientPlugin
from .llmclient_requests import LLMClientRequests
from .llmclient_vectorsearch import LLMClientVectorsearches
from .utils import (
    get_cached_llmclient_by_request,
    get_cached_llmclient_tool_counts,
    invalidate_cached_llmclient_by_hosts,
)

__all__ = [
    "LLMClientAgent",
    "LLMClientAPIKey",
    "LLMClientExtensions",
    "LLMClientPlugin",
    "LLMClientRequests",
    "LLMClientGuardrails",
    "LLMClientMCPClients",
    "LLMClientVectorsearches",
    "LLMClient",
    "LLMClientHelper",
    "get_cached_llmclient_by_request",
    "get_cached_llmclient_tool_counts",
    "invalidate_cached_llmclient_by_hosts",
    "validate_provider",
]
