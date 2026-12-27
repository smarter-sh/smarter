"""
Who administers an account, and so may manage the resources of its members.

The answer depends on three flags, on two different models, so it is given in one place.
:func:`user_administers_account` decides it for the ownership rules of the querysets, the manifests' brokers and the web
console alike. :attr:`~smarter.apps.core.account.models.user_profile.UserProfile.administers_account` is the same answer
for one profile.
"""

from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from .model import UserProfile


def user_administers_account(user: object, user_profile: Optional["UserProfile"]) -> bool:
    """
    Return whether a user administers an account, and so may manage the resources of its members.

    The private resources of other users are excepted, for everyone but a superuser.

    - A superuser administers every account.
    - A user with ``User.is_staff`` administers each account that they have a profile in, and no other. The same flag
      opens the Django admin site.
    - A user whose profile in the account has ``is_account_admin`` administers that account, and gains nothing else. It
      is the role of a department's administrator, in an organization of several accounts (ADR-036).

    :param user: The user, e.g. a request's. None, or an anonymous user, administers nothing.
    :param user_profile: The user's profile in the account. With None, or another user's profile, only a superuser
        administers the account.
    :returns: True if the user administers the account.
    """
    if user is None:
        return False
    # "is True", so that only a real flag counts, never e.g. a test double's automatic attribute.
    if getattr(user, "is_superuser", False) is True:
        return True
    if user_profile is None:
        return False
    user_pk = getattr(user, "pk", None)
    if user_pk is None:
        return False
    if user_profile.user_id != user_pk:  # type: ignore[attr-defined]
        return False
    if getattr(user, "is_staff", False) is True:
        return True
    retval = bool(user_profile.is_account_admin)
    return retval


__all__ = [
    "user_administers_account",
]
