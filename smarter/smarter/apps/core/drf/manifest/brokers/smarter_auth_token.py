"""
The broker of the deprecated kind ``SmarterAuthToken``, the former name of the kind ``AuthToken``.

Existing manifests of the former kind continue to work. The broker inherits everything from
:class:`~smarter.apps.core.drf.manifest.brokers.auth_token.SAMAuthTokenBroker` except the name of the kind.
"""

from typing import Type

from smarter.apps.core.drf.manifest.models.auth_token.deprecated import (
    DEPRECATED_MANIFEST_KIND,
    SAMSmarterAuthToken,
)

from .auth_token import SAMAuthTokenBroker


class SAMSmarterAuthTokenBroker(SAMAuthTokenBroker):
    """
    Carries out commands on an API key whose manifest has the kind ``SmarterAuthToken``.

    .. deprecated:: 1.15.0
        Deprecated on 2027-01-01. Maintenance of this kind stops on that date, and it is planned to be removed on
        2028-01-01. Use the kind ``AuthToken`` and its broker,
        :class:`~smarter.apps.core.drf.manifest.brokers.auth_token.SAMAuthTokenBroker`, instead.

    Both kinds act on the same API keys, so a key that was applied as one can be described, listed and deleted as the
    other. This broker differs only in the ``kind`` of the manifests that it accepts and returns.
    """

    _pydantic_model: Type[SAMSmarterAuthToken] = SAMSmarterAuthToken

    @property
    def kind(self) -> str:
        """
        Return the kind of the manifests that this broker handles.

        :returns: ``SmarterAuthToken``.
        """
        return DEPRECATED_MANIFEST_KIND


__all__ = ["SAMSmarterAuthTokenBroker"]
