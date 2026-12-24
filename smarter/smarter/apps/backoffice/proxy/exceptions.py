"""
Exceptions of the Proxy passthrough.

Each one is an HTTP error response to the caller: its :attr:`ProxyError.status` and
:attr:`ProxyError.code`. They derive from :class:`Exception`, not
:class:`~smarter.common.exceptions.SmarterException`, which logs every instance as an error:
most of them are the caller's mistakes, e.g. an unknown Proxy, and are logged as warnings.
"""

from http import HTTPStatus

from smarter.lib.typing import SmarterDictType


class ProxyError(Exception):
    """Base class of the Proxy passthrough's errors: a 502 Bad Gateway, unless a subclass says otherwise."""

    status: int = HTTPStatus.BAD_GATEWAY
    code: str = "proxy_error"

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)

    def to_dict(self) -> SmarterDictType:
        """The error, in the shape that the OpenAI and Anthropic SDKs report: ``{"error": {...}}``."""
        return {"error": {"message": self.message, "type": "smarter_proxy_error", "code": self.code}}


class ProxyNotFoundError(ProxyError):
    """No Proxy of that name exists that the caller may use."""

    status = HTTPStatus.NOT_FOUND
    code = "proxy_not_found"


class ProxyInactiveError(ProxyError):
    """The Proxy is inactive: spec.isActive is false."""

    status = HTTPStatus.FORBIDDEN
    code = "proxy_inactive"


class ProxyPathNotAllowedError(ProxyError):
    """The path is not one of the Proxy's spec.allowedPaths, or would leave its base URL."""

    status = HTTPStatus.FORBIDDEN
    code = "path_not_allowed"


class ProxyBudgetExceededError(ProxyError):
    """A budget's resource lock forbids charges to the Proxy, its Provider, the caller, or the caller's account."""

    status = HTTPStatus.PAYMENT_REQUIRED
    code = "budget_exceeded"


class ProxyConfigurationError(ProxyError):
    """The Proxy cannot forward requests: it has no base URL or API key, or its host is not allowed."""

    status = HTTPStatus.SERVICE_UNAVAILABLE
    code = "proxy_misconfigured"


class ProxyUpstreamError(ProxyError):
    """The provider's API could not be reached."""

    status = HTTPStatus.BAD_GATEWAY
    code = "upstream_unreachable"


class ProxyUpstreamTimeoutError(ProxyError):
    """The provider's API did not respond within the Proxy's spec.timeout."""

    status = HTTPStatus.GATEWAY_TIMEOUT
    code = "upstream_timeout"


class ProxyGuardrailBlockedError(ProxyError):
    """
    A guardrail of the Proxy blocked the caller's request, or the provider's answer.

    Its body is in the provider API's own error format, e.g. Anthropic's for ``messages``, so that the caller's SDK
    raises it like any request that the provider refuses. See :func:`smarter.apps.backoffice.proxy.guardrails.formats.vendor_error`.

    :param message: The guardrail's message, for the caller.
    :param body: The error response's body, in the provider API's format.
    :param guardrail_stage: Where the guardrail blocked: ``input`` for the request, ``output`` for the answer.
    """

    status = HTTPStatus.BAD_REQUEST
    code = "content_filter"

    def __init__(self, message: str, body: SmarterDictType, guardrail_stage: str = "input"):
        super().__init__(message)
        self.body = body
        self.guardrail_stage = guardrail_stage

    def to_dict(self) -> SmarterDictType:
        """The error, in the provider API's own format."""
        return self.body


__all__ = [
    "ProxyBudgetExceededError",
    "ProxyConfigurationError",
    "ProxyError",
    "ProxyGuardrailBlockedError",
    "ProxyInactiveError",
    "ProxyNotFoundError",
    "ProxyPathNotAllowedError",
    "ProxyUpstreamError",
    "ProxyUpstreamTimeoutError",
]
