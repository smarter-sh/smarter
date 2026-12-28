"""
The exceptions of the LLMHost service layer.

All of them are an :class:`LLMHostServiceError`, which the REST api, the broker and the Celery tasks catch.
:data:`LLMHOST_UNAVAILABLE_ERRORS` says which of them a client may retry later.
"""

from smarter.apps.backoffice.llmhost.exceptions import SmarterLLMHostException


class LLMHostServiceError(SmarterLLMHostException):
    """Base class of the LLMHost service layer's exceptions."""


class LLMHostConfigurationError(LLMHostServiceError):
    """The LLMHost's spec is invalid, or refers to something that does not exist, e.g. a Secret."""


class LLMHostClusterError(LLMHostServiceError):
    """The Kubernetes cluster is unavailable, or rejected the LLMHost's resources."""


class LLMHostComputeError(LLMHostServiceError):
    """An LLMHost does not fit its compute, or the compute's node group cannot be managed."""


class LLMHostBudgetExceededError(LLMHostServiceError):
    """A budget's resource lock forbids charges to the LLMHost's compute, its owner, or their account."""


class LLMHostDiscoveryError(LLMHostServiceError):
    """A model catalog is unavailable, or does not have the model."""


LLMHOST_UNAVAILABLE_ERRORS: tuple[type[LLMHostServiceError], ...] = (LLMHostClusterError, LLMHostDiscoveryError)
"""
The service errors that mean that a dependency, the cluster or a model catalog, is unavailable.

They are a 503, which a client may retry later. Every other service error is the request's, a 400. The REST api and the
cli's LLMHost broker both answer this way.
"""
