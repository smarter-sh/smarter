"""
The first layer of the request mixin: what a client states about itself in the headers of its request.

Different programs call Smarter: the CLI, an SDK, the chat window on a customer's website, or a script. The headers are
where such a program presents its API key, and where it can say who it is and what it supports. An SDK, for example,
might send::

    Authorization: Token <API key>
    X-Smarter-Client: <the SDK's name>
    X-Smarter-Capabilities: chat-contract-v2

:class:`SmarterRequestHeadersMixin` has a property for each header that Smarter defines, and for ``Authorization``. A
property returns None if the header is missing, or if there is no request yet, so the layers above it, and the views and
brokers that inherit from it, need no checks of their own.

**How it works**

For the request above, ``api_token`` is the key itself, without the word ``Token``. ``Bearer`` is accepted too, because
clients of the OpenAI API send it. :class:`~smarter.apps.core.account.mixins.request.base.SmarterRequestBase`, the next
layer, authenticates the user with the key.

**Security**

- Only the API key is verified. A client can write anything into the other headers, so they are suitable for logs and
  for choosing a response format, but never for deciding what a user may do.
- Never log the ``Authorization`` header, because it contains the key.
"""

import uuid
from functools import cached_property
from typing import Optional

from smarter.apps.core.account.mixins.account import AccountMixin

from .utils import SmarterRequestType


class SmarterRequestHeadersMixin(AccountMixin):
    """
    The headers of a request, each as a property.

    It is the first layer of :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin`, and isn't
    instantiated on its own. It adds the headers to :class:`~smarter.apps.core.account.mixins.account.AccountMixin`, and
    needs only the request, which :class:`~smarter.apps.core.account.mixins.request.base.SmarterRequestBase` sets.

    - :attr:`api_token` is the key in the ``Authorization`` header, which authenticates the request.
    - ``smarter_client``, ``smarter_client_version``, ``smarter_client_type``, ``smarter_request_id`` and
      ``smarter_capabilities`` are what the client reports about itself. They are not verified, so no permission may
      depend on them.
    """

    _smarter_request: SmarterRequestType

    def _header(self, name: str) -> Optional[str]:
        """
        Return the value of a request header.

        :param name: The header's name, e.g. ``"Authorization"``.
        :returns: The header's value, or None if there is no request, the request has no
            headers, or the header is missing.
        """
        if not self._smarter_request:
            return None
        if not hasattr(self._smarter_request, "headers"):
            return None
        return self._smarter_request.headers.get(name)

    @property
    def smarter_client(self) -> Optional[str]:
        """
        Return the name of the client that sent the request, from the ``X-Smarter-Client`` header.

        :returns: The header's value, or None if it is missing.
        """
        return self._header("X-Smarter-Client")

    @property
    def smarter_client_version(self) -> Optional[str]:
        """
        Return the version of the client that sent the request, from the ``X-Smarter-ClientVersion`` header.

        :returns: The header's value, or None if it is missing.
        """
        return self._header("X-Smarter-ClientVersion")

    @property
    def smarter_client_type(self) -> Optional[str]:
        """
        Return the type of the client that sent the request, from the ``X-Smarter-ClientType`` header.

        :returns: The header's value, or None if it is missing.
        """
        return self._header("X-Smarter-ClientType")

    @property
    def smarter_request_id(self) -> Optional[str]:
        """
        Return the id that the client gave the request, from the ``X-Smarter-RequestId`` header.

        :returns: The header's value, or None if it is missing. See :meth:`generate_smarter_request_id`.
        """
        return self._header("X-Smarter-RequestId")

    def generate_smarter_request_id(self) -> str:
        """
        Generate a unique identifier for the request.

        :returns: A random uuid4, as 32 hexadecimal characters.
        """
        return uuid.uuid4().hex

    @property
    def smarter_capabilities(self) -> Optional[str]:
        """
        Return the capabilities that the client reports, from the ``X-Smarter-Capabilities`` header.

        :returns: The header's value, or None if it is missing.
        """
        return self._header("X-Smarter-Capabilities")

    @property
    def auth_header(self) -> Optional[str]:
        """
        Return the request's ``Authorization`` header, which contains its API key.

        Never log it. :attr:`api_token` extracts the key.

        :returns: The header's value, or None if it is missing.
        """
        return self._header("Authorization")

    @cached_property
    def api_token(self) -> Optional[bytes]:
        """
        Return the API key in the request's ``Authorization`` header.

        The header's value is ``Token <key>`` or ``Bearer <key>``.

        :returns: The API key, as bytes, or None if the header is missing or has neither prefix.
        """
        if isinstance(self.auth_header, str) and self.auth_header.startswith("Token "):
            return self.auth_header.split("Token ")[1].encode()

        if isinstance(self.auth_header, str) and self.auth_header.startswith("Bearer "):
            return self.auth_header.split("Bearer ")[1].encode()
        return None
