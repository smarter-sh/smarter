"""
The authentication methods of an ApiConnection.

The validator of ``spec.connection.authMethod`` accepts these values and no others.
:meth:`ApiConnection.request_headers() <smarter.apps.backoffice.connection.models.ApiConnection.request_headers>` turns
the method into an ``Authorization`` header.
"""

from smarter.lib.manifest.enum import SmarterEnumAbstract


class AuthMethods(SmarterEnumAbstract):
    """
    How Smarter authenticates to an API: the values of ``spec.connection.authMethod``.

    .. code-block:: python

        AuthMethods.all()  # ["none", "basic", "token", "oauth"]
    """

    NONE = "none"
    """Send no credential."""

    BASIC = "basic"
    """Send ``Authorization: Basic <api key>``.

    The Secret must hold the base64-encoded credentials.
    """

    TOKEN = "token"
    """Send ``Authorization: Bearer <api key>``."""

    OAUTH = "oauth"
    """Reserved for OAuth, which isn't implemented: no credential is sent."""
