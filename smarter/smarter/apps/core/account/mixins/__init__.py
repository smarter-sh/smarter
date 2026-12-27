"""
The identity mixins: how a class finds out whose request it is handling.

Views, brokers, plugins and helpers all need the current user and account, and they receive them in different forms: a
request, an API key, a UserProfile, or a user and an account. These mixins accept any of the forms, and give the class
the same ``user``, ``account`` and ``user_profile`` properties.

- :mod:`~smarter.apps.core.account.mixins.account`: :class:`~smarter.apps.core.account.mixins.account.AccountMixin`
  resolves the account, user and user profile, from a request, an API key or arguments. Use it for a class that needs
  only the identity, e.g. a plugin.
- :mod:`~smarter.apps.core.account.mixins.request`:
  :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin` extends ``AccountMixin`` with what the request
  itself carries: its URL, the LLMClient that the URL names, its body and its prompt session. Use it for a view or a
  broker. Import it from its own package: this one doesn't export it.
"""

from .account import AccountMixin, AccountNumberType, ApiTokenType, UserType

__all__ = [
    "AccountMixin",
    "AccountNumberType",
    "ApiTokenType",
    "UserType",
]
