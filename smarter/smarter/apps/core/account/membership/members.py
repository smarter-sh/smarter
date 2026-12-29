"""
The members of an account: its administrators, users and profiles, and the check for the platform's own staff.

:mod:`smarter.apps.core.account.membership` exports the public names of this module, and callers import them from there.
The cached lookups of accounts and users are in :mod:`smarter.apps.core.account.caching`.

**What it provides**

- **Administrators**: :func:`set_account_admin` makes a user the administrator of one account.
  :func:`delete_created_admin_user` deletes the administrator that the platform created for an account, once the account
  is deleted.
- **Members**: :func:`get_users_for_account` and :func:`get_user_profiles_for_account`.
- **Account numbers**: :func:`account_number_from_url` finds the account that a deployed LLMClient's URL names.
- **Platform staff**: :func:`is_platform_staff` is a security check. It decides who may use what is reserved for the
  people who run the platform, such as an LLMClient that is marked as staff only.
"""

import re
from typing import Optional

from cache_results import cache_results
from typing_extensions import deprecated

from smarter.apps.core.account.caching import (
    account_admin_username,
    get_cached_admin_user_for_account,
    smarter_cached_objects,
)
from smarter.apps.core.account.models import (
    Account,
    User,
    UserProfile,
)
from smarter.apps.core.account.signals import account_admin_granted
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

SMARTER_ACCOUNT_NUMBER_PATTERN = re.compile(SmarterValidator.SMARTER_ACCOUNT_NUMBER_REGEX)


def set_account_admin(user_profile: UserProfile, is_account_admin: bool = True) -> None:
    """
    Make the profile's user the administrator of its account, and only of that account.

    It grants the role, ``UserProfile.is_account_admin``, and never revokes it: ``is_account_admin=False``
    leaves the profile unchanged. An account's administrator is never made a superuser, who may read every account.

    **Side effects:** it saves the profile and sends ``account_admin_granted``, unless the user already has the role.

    :param user_profile: The user's profile in the account.
    :param is_account_admin: Whether to grant the role.
    """
    if not is_account_admin:
        return
    if user_profile.is_account_admin:
        return
    user_profile.is_account_admin = True
    user_profile.save()
    account_admin_granted.send(sender=UserProfile, user_profile=user_profile)


def delete_created_admin_user(account_number: str) -> bool:
    """
    Delete the admin user that the platform created for an account, once that user has no profile.

    :func:`~smarter.apps.core.account.caching.get_cached_admin_user_for_account` creates the user, whose username is
    ``<account number>-admin``, for an account that has no administrator. The user exists only for that account. When
    the account is deleted, the user's profile is deleted with it, but the user itself would remain and belong to no
    account.

    :param account_number: The deleted account's number.
    :returns: True if a user was deleted. False if there is no such user, or it still has a profile.
    """
    username = account_admin_username(account_number)
    created_admin = User.objects.filter(username=username).first()
    if created_admin is None:
        return False
    if UserProfile.objects.filter(user=created_admin).exists():
        return False
    created_admin.delete()
    logger.info(
        "deleted the admin user of account %s",
        account_number,
    )
    return True


def account_number_from_url(url: Optional[str] = None, invalidate: Optional[bool] = False) -> Optional[str]:
    """
    Return the account number in a URL, such as that of a deployed LLMClient's host.

    The result is cached.

    The number is found by its format alone. The function doesn't check that such an account exists.

    :param url: The URL.
    :param invalidate: True to clear the cached result first.
    :returns: The account number, or None if the URL is empty, isn't a string, or contains no account number.

    **Example usage**::

        account_number_from_url(url="https://hr.3141-5926-5359.alpha.api.example.com/")  # '3141-5926-5359'
    """
    if not url:
        return None
    if not isinstance(url, str):
        logger.warning("invalid URL type: %s", type(url))
        return None

    @cache_results()
    def _account_number_from_url(url: str, class_name=Account.__name__) -> Optional[str]:
        """
        Search a URL for an account number.

        The result is cached.

        :param url: The URL.
        :param class_name: The class's name, which is part of the cache key.
        :returns: The account number, or None if the URL has none.
        """
        match = SMARTER_ACCOUNT_NUMBER_PATTERN.search(url)
        retval = match.group(0) if match else None
        if retval is not None:
            logger.debug("extracted and cached account number %s from URL %s", retval, url)
        return retval

    if invalidate:
        _account_number_from_url.invalidate(url, class_name=Account.__name__)

    return _account_number_from_url(url, class_name=Account.__name__)


def get_users_for_account(account: Account) -> list[User]:
    """
    Return the users who have a profile in an account.

    :param account: The account.
    :returns: The users, or an empty list.
    :raises SmarterValueError: If ``account`` is None.
    """
    if not account:
        raise SmarterValueError("Account is required")
    users = User.objects.filter(user_profile__account=account)
    return [*users]


def get_user_profiles_for_account(account: Account) -> list[UserProfile]:
    """
    Return the user profiles of an account.

    :param account: The account.
    :returns: The profiles, or an empty list.
    :raises SmarterValueError: If ``account`` is None.
    """
    if not account:
        raise SmarterValueError("Account is required")

    user_profiles = UserProfile.objects.filter(account=account)
    return list(user_profiles)


@deprecated(
    "This function is deprecated and may be removed in a future release. Please use with_ownership_permission_for() instead."
)
def valid_resource_owners_for_user(user_profile: Optional[UserProfile]) -> list[UserProfile]:
    """
    Return the profiles whose resources a user may use: the user's own, and the Smarter admin's.

    Deprecated. Use ``with_ownership_permission_for()`` of a resource's manager instead
    (:class:`~smarter.apps.core.account.models.MetaDataWithOwnershipModelManager`).

    :param user_profile: The user's profile, or None.
    :returns: The user's profile and the Smarter admin's, or only the Smarter admin's if ``user_profile`` is None.
    """
    logger.debug("called with user_profile: %s", user_profile)

    if not user_profile:
        return [smarter_cached_objects.smarter_admin_user_profile]

    account_admin = get_cached_admin_user_for_account(invalidate=False, account=user_profile.account)

    if not isinstance(account_admin, UserProfile):
        return [user_profile, smarter_cached_objects.smarter_admin_user_profile]
    return [user_profile, account_admin, smarter_cached_objects.smarter_admin_user_profile]


def is_platform_staff(user: Optional[object]) -> bool:
    """
    Return whether a user is one of the platform's own staff: an active staff user of the Smarter account.

    ``User.is_staff`` alone means that a user administers each account they belong to, so many customer accounts' admins
    have it, and some of them are superusers too. (An account admin may instead have ``UserProfile.is_account_admin``,
    which administers one account and is never platform staff.) The platform's staff are the staff users of the Smarter
    account (``SMARTER_ACCOUNT_NUMBER``), which runs the platform. Users who sign up themselves also join the Smarter
    account, but not as staff.

    This is a security check, so its result is never cached: a user who stops being staff, or leaves the
    Smarter account, loses access at once.

    **Side effects:** one database query, for the user's profile in the Smarter account.

    :param user: The user. Any other value, e.g. an ``AnonymousUser`` or None, is not staff.
    :returns: True if the user is active, staff, and has a profile in the Smarter account.
    """
    if not isinstance(user, User):
        return False
    if not user.is_active:
        return False
    if not user.is_staff:
        return False
    smarter_account = smarter_cached_objects.smarter_account
    in_smarter_account = UserProfile.objects.filter(user=user, account=smarter_account).exists()
    return in_smarter_account


__all__ = [
    "account_number_from_url",
    "delete_created_admin_user",
    "get_user_profiles_for_account",
    "get_users_for_account",
    "is_platform_staff",
    "set_account_admin",
    "valid_resource_owners_for_user",
]
