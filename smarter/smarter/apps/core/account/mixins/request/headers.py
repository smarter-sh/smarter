"""The request's headers: the Smarter client's ``X-Smarter-*`` headers and the ``Authorization`` header."""

import uuid
from functools import cached_property
from typing import Optional

from smarter.apps.core.account.mixins.account import AccountMixin

from .utils import SmarterRequestType


class SmarterRequestHeadersMixin(AccountMixin):
    """
    Read the request's headers.

    The first layer of :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin`. It needs only the
    request, which :class:`~smarter.apps.core.account.mixins.request.base.SmarterRequestBase` sets.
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
        Get the smarter client name from the request.

        This property checks for the "X-Smarter-Client" header in the request headers.

        Example::

            request_mixin = SmarterRequestMixin(request)
            client_name = request_mixin.smarter_client

        :returns: The value of the "X-Smarter-Client" header as a string, or None if not present.
        """
        return self._header("X-Smarter-Client")

    @property
    def smarter_client_version(self) -> Optional[str]:
        """
        Get the smarter client version from the request.

        This property checks for the "X-Smarter-ClientVersion" header in the request headers.

        Example::

            request_mixin = SmarterRequestMixin(request)
            client_version = request_mixin.smarter_client_version

        :returns: The value of the "X-Smarter-ClientVersion" header as a string, or None if not present.
        """
        return self._header("X-Smarter-ClientVersion")

    @property
    def smarter_client_type(self) -> Optional[str]:
        """
        Get the smarter client type from the request.

        This property checks for the "X-Smarter-ClientType" header in the request headers.

        Example::

            request_mixin = SmarterRequestMixin(request)
            client_type = request_mixin.smarter_client_type

        :returns: The value of the "X-Smarter-ClientType" header as a string, or None if not present.
        """
        return self._header("X-Smarter-ClientType")

    @property
    def smarter_request_id(self) -> Optional[str]:
        """
        Get the smarter request ID from the request.

        This property checks for the "X-Smarter-RequestId" header in the request headers.

        Example::

            request_mixin = SmarterRequestMixin(request)
            request_id = request_mixin.smarter_request_id

        :returns: The value of the "X-Smarter-RequestId" header as a string, or None if not present.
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
        Get the smarter capabilities from the request.

        This property checks for the "X-Smarter-Capabilities" header in the request headers.

        Example::

            request_mixin = SmarterRequestMixin(request)
            capabilities = request_mixin.smarter_capabilities

        :returns: The value of the "X-Smarter-Capabilities" header as a string, or None if not present.
        """
        return self._header("X-Smarter-Capabilities")

    @property
    def auth_header(self) -> Optional[str]:
        """
        Get the Authorization header from the request.

        Example::

            request_mixin = SmarterRequestMixin(request)
            print(request_mixin.auth_header)

        This property checks for the "Authorization" header in the request headers.

        :returns: The value of the "Authorization" header as a string, or None if not present.
        """
        return self._header("Authorization")

    @cached_property
    def api_token(self) -> Optional[bytes]:
        """
        Get the API token from the request's ``Authorization`` header.

        The header's value is ``Token <key>`` or ``Bearer <key>``.

        Example::

            request_mixin = SmarterRequestMixin(request)
            token = request_mixin.api_token

        :returns: The API token as bytes, or None if the header is missing or has neither prefix.
        """
        if isinstance(self.auth_header, str) and self.auth_header.startswith("Token "):
            return self.auth_header.split("Token ")[1].encode()

        if isinstance(self.auth_header, str) and self.auth_header.startswith("Bearer "):
            return self.auth_header.split("Bearer ")[1].encode()
        return None
