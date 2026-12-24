"""
Signals of token authentication: a request, a success and a failure.

:class:`~smarter.apps.core.platform.api.token_authentication.SmarterTokenAuthentication` and the
api key middleware, :class:`~smarter.apps.core.drf.middleware.SmarterTokenAuthenticationMiddleware`, send them.
:mod:`smarter.apps.core.platform.receivers` logs them. A token is always sent masked.
"""

from django.dispatch import Signal

smarter_token_authentication_request = Signal()
"""
Sent when a request presents an api key, before it is checked.

Arguments:
    token (str): The masked key.
    url (Optional[str]): The request's url, or None when the sender doesn't know it.

Example::

    smarter_token_authentication_request.send(sender=self.__class__, token=masked_token, url=url)
"""

smarter_token_authentication_success = Signal()
"""
Sent when an api key authenticates its user.

Arguments:
    user (User): The key's user.
    token (str): The masked key.

Example::

    smarter_token_authentication_success.send(sender=self.__class__, user=user, token=masked_token)
"""

smarter_token_authentication_failure = Signal()
"""
Sent when an api key is refused: unknown, inactive, expired, scoped to one resource, or used from an address.

outside its allowed networks.

Arguments:
    user (User): The key's user, or an anonymous user when the key is unknown.
    token (str): The masked key.
    error (Exception): The authentication error.

Example::

    smarter_token_authentication_failure.send(sender=self.__class__, user=user, token=masked_token, error=error)
"""
