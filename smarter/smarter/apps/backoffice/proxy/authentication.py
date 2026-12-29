"""
Authentication of the Proxy passthrough's callers, with a Smarter API key.

A Proxy's callers use the provider's own SDK, with the Proxy's URL as its base URL, and a
Smarter API key in place of the provider's. Each SDK sends its API key in its own header, so
:class:`SmarterProxyAuthentication` reads the Smarter API key from any of them. See
:data:`~smarter.apps.backoffice.proxy.const.CREDENTIAL_HEADERS`.

.. code-block:: python

    from openai import OpenAI

    client = OpenAI(
        base_url="https://platform.smarter.sh/api/v1/proxy/openai/",
        api_key="<your Smarter API key>",
    )

A key may be scoped to one Proxy (its ``resource_scope`` is the Proxy's record locator): such a
key authenticates here, and nowhere else in the Smarter API, and the passthrough refuses it for
any other Proxy.
"""

from typing import Optional

from django.contrib.auth.models import User
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request

from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.platform.api.token_authentication import (
    SmarterTokenAuthentication,
)
from smarter.common.mixins.middleware_mixin import trusted_client_ip
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROXY_LOGGING])

AUTHORIZATION_SCHEMES = ("bearer", "token")
"""The schemes of the ``Authorization`` header that may precede a Smarter API key, in lower case."""

API_KEY_HEADERS = ("HTTP_X_API_KEY", "HTTP_X_GOOG_API_KEY", "HTTP_API_KEY")
"""
The ``request.META`` keys of the headers in which other SDKs send an API key.

They are Anthropic's ``x-api-key``, Google Gemini's ``x-goog-api-key`` and Azure OpenAI's ``api-key``.
"""


def get_api_key(request: Request) -> Optional[str]:
    """
    Return the Smarter API key of a request.

    It is that of the ``Authorization`` header, ``Bearer <key>`` or ``Token <key>``, or else of the ``x-api-key``,
    ``x-goog-api-key`` or ``api-key`` header.

    :param request: The request.
    :returns: The API key, or None if there is none.
    :raises AuthenticationFailed: If the ``Authorization`` header is malformed.
    """
    authorization = request.META.get("HTTP_AUTHORIZATION", "").strip()
    if authorization:
        parts = authorization.split()
        if len(parts) != 2 or parts[0].lower() not in AUTHORIZATION_SCHEMES:
            raise AuthenticationFailed("Invalid Authorization header. Use 'Authorization: Bearer <Smarter API key>'.")
        return parts[1]
    for header in API_KEY_HEADERS:
        value = request.META.get(header, "").strip()
        if value:
            return value
    return None


class SmarterProxyTokenAuthentication(SmarterTokenAuthentication):
    """
    Smarter's token authentication, which also accepts a key scoped to one resource.

    The passthrough checks that the resource is the Proxy that the request is for.
    """

    allow_scoped = True
    """Whether a key scoped to one resource authenticates."""


class SmarterProxyAuthentication(BaseAuthentication):
    """
    Authenticate a Proxy's caller by a Smarter API key, in any of the headers that LLM SDKs use.

    The key is verified by :class:`~smarter.apps.core.platform.api.token_authentication.SmarterTokenAuthentication`,
    as for the rest of the Smarter API: it must exist, be active, and not have expired. A key scoped
    to one resource also authenticates here (see :class:`SmarterProxyTokenAuthentication`): the
    passthrough refuses it for any Proxy but its own.
    """

    def authenticate(self, request: Request) -> Optional[tuple[User, SmarterAuthToken]]:
        """
        Authenticate the request by the Smarter API key in its headers.

        :param request: The request.
        :returns: The user and token, or None when the request carries no API key, so that other
            authenticators may try.
        :raises AuthenticationFailed: when the key does not exist or is inactive.
        """
        api_key = get_api_key(request)
        if not api_key:
            return None
        authentication = SmarterProxyTokenAuthentication(client_address=trusted_client_ip(request))
        retval = authentication.authenticate_credentials(api_key.encode("utf-8"))
        return retval

    def authenticate_header(self, request: Request) -> str:
        """
        Return the ``WWW-Authenticate`` header of a refused request.

        With it, Django REST framework answers with 401 rather than 403.

        :param request: The request.
        :returns: The header's value.
        """
        return 'Bearer realm="smarter-proxy"'


__all__ = ["SmarterProxyAuthentication", "SmarterProxyTokenAuthentication", "get_api_key"]
