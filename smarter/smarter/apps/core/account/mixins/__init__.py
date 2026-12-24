"""
The mixins that tell a class whose request it handles.

- :mod:`~smarter.apps.core.account.mixins.account`: :class:`~smarter.apps.core.account.mixins.account.AccountMixin`
  resolves the account, user and user profile, from a request, an API key or arguments.
- :mod:`~smarter.apps.core.account.mixins.request`:
  :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin` adds what the request itself
  carries: its url, the LLMClient that the url names, its body and its prompt session.
"""

from .account import AccountMixin, AccountNumberType, ApiTokenType, UserType

__all__ = [
    "AccountMixin",
    "AccountNumberType",
    "ApiTokenType",
    "UserType",
]
