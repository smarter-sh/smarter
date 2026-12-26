"""
The signals that tell the rest of the platform that somebody used an API key.

An operator needs to know when keys fail: a script that still uses an expired key, or a stranger who tries stolen ones.
The code that checks a key only announces what happened, and any app can listen without changing it.
:mod:`smarter.apps.core.platform.receivers` is the listener that writes the log.

**What it provides**

- :data:`smarter_token_authentication_request`: a request presented a key.
- :data:`smarter_token_authentication_success`: the key was accepted.
- :data:`smarter_token_authentication_failure`: the key was refused, and why.

**Rules**

- Two senders use them: :class:`~smarter.apps.core.platform.api.token_authentication.SmarterTokenAuthentication`, and
  the middleware :class:`~smarter.apps.core.drf.middleware.SmarterTokenAuthenticationMiddleware`, which calls it. One
  request may therefore send the same signal twice, with a different ``sender``.
- The key in a signal is always masked.
"""

from django.dispatch import Signal

smarter_token_authentication_request = Signal()
"""
Sent when a request presents an API key, before it is checked.

Arguments:
    token (str): The masked key.
    url (Optional[str]): The request's URL, or None if the sender doesn't know it.

Example::

    smarter_token_authentication_request.send(sender=self.__class__, token=masked_token, url=url)
"""

smarter_token_authentication_success = Signal()
"""
Sent when an API key authenticates its user.

Arguments:
    user (User): The key's user.
    token (str): The masked key.

Example::

    smarter_token_authentication_success.send(sender=self.__class__, user=user, token=masked_token)
"""

smarter_token_authentication_failure = Signal()
"""
Sent when an API key is refused.

The key is unknown, inactive, expired or limited to one resource, or was used from an address outside its allowed
networks.

Arguments:
    user (User): The key's user, or an anonymous user if the key is unknown or the middleware sends the signal.
    token (str): The masked key.
    error (Exception): The authentication error.

Example::

    smarter_token_authentication_failure.send(sender=self.__class__, user=user, token=masked_token, error=error)
"""
