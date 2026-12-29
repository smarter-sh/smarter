"""
Cached lookups of accounts, users and user profiles, and the Smarter account's own objects.

Nearly every request needs the user, their account and their profile, often several times. These functions read each one
from the cache, and query the database only when it isn't there. Like each app's ``caching`` module (e.g.
:mod:`smarter.apps.frontoffice.llmclient.caching`), this one caches with ``@cache_results``.

**What it provides**

- **The Smarter account's objects**: :data:`smarter_cached_objects` holds the Smarter account, its admin's profile and
  the platform admin, each loaded when it is first used.
- **Accounts**: :func:`get_cached_default_account` returns the account that a new user joins, and
  :func:`get_cached_account_for_user` the account that a user acts in.
- **Users**: :func:`get_cached_user_for_user_id` and :func:`get_cached_user_for_username`.
- **Profile images**: :func:`get_cached_avatar_url`.
- **An account's administrator**: :func:`get_cached_admin_user_for_account`, which creates a user if the account has no
  administrator.

**Rules**

- A lookup that finds nothing raises the model's ``DoesNotExist``. It never returns None.
- After a change, call the function with ``invalidate=True``: it clears the cached value, and then reads the new one.
  :mod:`~smarter.apps.core.account.receivers` does this when a User is saved.
- Pass ``user``, ``user_id`` and ``username`` by keyword, because ``invalidate`` is the first parameter of most of
  these functions.
- The profile that a user chose in the web console's user menu takes precedence, for the length of the request. See
  :mod:`smarter.apps.core.account.session.profile_selection`.
"""

from typing import Optional, Union

from cache_results import cache_results
from django.contrib.auth.models import AnonymousUser
from django.db.models import Q
from django.templatetags.static import static
from typing_extensions import deprecated

from smarter.common.conf import smarter_settings
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.common.exceptions import SmarterConfigurationError
from smarter.common.utils import mask_email
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import (
    Account,
    User,
    UserProfile,
)
from .models.user_profile import DEFAULT_PROFILE_IMAGE

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING, SmarterWaffleSwitches.CACHE_LOGGING]
)


# commonly fetched objects
# ----------------------------
# pylint: disable=W0613
class SmarterCachedObjects:
    """
    The Smarter account and its administrators, loaded once per process and then reused.

    The platform acts on behalf of the Smarter account in many places, for example to find the built-in resources that
    every account shares. This class spares each of them a query. Its one instance is :data:`smarter_cached_objects`,
    which is created when this module is imported. Use that instance, rather than creating another.

    Creating the instance reads nothing. Each property reads its object from the database when it is first used, so that
    the module can be imported before the platform has a Smarter account.

    - :attr:`smarter_account`: the Smarter account.
    - :attr:`smarter_admin_user_profile` and :attr:`smarter_admin`: a superuser's profile in that account, and its user.
    - :attr:`admin_user`: the platform admin, whose username is ``smarter_settings.platform_admin_username``.

    The admin objects are kept in the process, and refreshed from the database when a cache entry expires.
    """

    _smarter_admin_user_profile: Optional[UserProfile] = None
    _admin_user: Optional[User] = None

    def __init__(self):
        """Set the prefix of the instance's cache keys, which contains its id, so that each process has its own entries."""
        self.base_cache_key = f"{__name__}.{SmarterCachedObjects.__name__}[{id(self)}]"

    @property
    def smarter_account(self) -> Account:
        """
        Return the Smarter account, the one whose number is ``SMARTER_ACCOUNT_NUMBER``.

        :returns: The Smarter account.
        :raises Account.DoesNotExist: If this platform has no Smarter account yet.
        """
        retval = Account.get_cached_object(account_number=SMARTER_ACCOUNT_NUMBER)
        if not retval:
            raise SmarterConfigurationError(
                f"Smarter account with account number {SMARTER_ACCOUNT_NUMBER} does not exist."
            )
        return retval

    @property
    def smarter_admin(self) -> User:
        """
        Return the user of :attr:`smarter_admin_user_profile`.

        :returns: A superuser of the Smarter account.
        """
        return self.smarter_admin_user_profile.user

    @property
    def smarter_admin_user_profile(self) -> UserProfile:
        """
        Return the profile of the first superuser in the Smarter account.

        The profile is loaded on first access and then kept. Later accesses refresh it from the database whenever the
        cache entry that marks it as current has expired. If the profile was deleted in the meantime, it is looked up
        again on the next access.

        :returns: The profile, or None if the Smarter account has no superuser.
        :raises Account.DoesNotExist: If this platform has no Smarter account yet.
        """

        @cache_results(cache_key=self.base_cache_key + ".smarter_admin_user_profile")
        def _requery_smarter_admin_user_profile(class_name=SmarterCachedObjects.__name__) -> None:
            """
            Refresh the profile from the database.

            The call is cached, so it does so only once per cache lifetime.

            If the profile was deleted, it is forgotten, and the next access searches for one again.

            :param class_name: Unused, because the cache key is fixed.
            """
            if isinstance(self._smarter_admin_user_profile, UserProfile):
                logger.debug(
                    "re-queried %s",
                    self._smarter_admin_user_profile,
                )
                try:
                    self._smarter_admin_user_profile.refresh_from_db()
                except UserProfile.DoesNotExist:
                    self._smarter_admin_user_profile = None
                    _requery_smarter_admin_user_profile.invalidate(class_name=SmarterCachedObjects.__name__)

        if not self._smarter_admin_user_profile:
            try:
                user_profile = (
                    UserProfile.objects.filter(account=self.smarter_account).filter(user__is_superuser=True).first()
                )
                self._smarter_admin_user_profile = user_profile
                logger.debug(
                    "initialized %s",
                    user_profile,
                )
                return self._smarter_admin_user_profile  # type: ignore[return-value]
            except UserProfile.DoesNotExist as e:
                raise SmarterConfigurationError("No superuser user profile found for smarter account") from e

        _requery_smarter_admin_user_profile(class_name=SmarterCachedObjects.__name__)
        return self._smarter_admin_user_profile  # type: ignore[return-value]

    @property
    def admin_user(self) -> User:
        """
        Return the platform admin: the superuser named by ``smarter_settings.platform_admin_username``.

        The user is loaded on first access and then kept. Later accesses refresh it from the database whenever the cache
        entry that marks it as current has expired.

        :returns: The platform admin.
        :raises SmarterConfigurationError: If there is no superuser with that username.
        """

        @cache_results(cache_key=self.base_cache_key + ".admin_user")
        def _requery_admin_user(class_name=SmarterCachedObjects.__name__) -> None:
            """
            Refresh the user from the database.

            The call is cached, so it does so only once per cache lifetime.

            :param class_name: Unused, because the cache key is fixed.
            """
            if self._admin_user:
                self._admin_user.refresh_from_db()
            logger.debug(
                "re-queried %s",
                self._admin_user,
            )

        if not self._admin_user:
            try:
                self._admin_user = User.objects.get(
                    username=smarter_settings.platform_admin_username, is_superuser=True
                )
                logger.debug(
                    "initialized %s",
                    self._admin_user,
                )
                return self._admin_user
            except User.DoesNotExist as e:
                raise SmarterConfigurationError("No superuser found for smarter account") from e

        _requery_admin_user(class_name=SmarterCachedObjects.__name__)
        return self._admin_user  # type: ignore[return-value]


smarter_cached_objects = SmarterCachedObjects()
"""The one instance of :class:`SmarterCachedObjects`, through which every app reaches the Smarter account."""


def get_cached_default_account(invalidate: bool = False) -> Account:
    """
    Return the default account, the one whose ``is_default_account`` is True.

    A user who signs up in the web console joins this account.

    :param invalidate: True to clear the cached account first.
    :returns: The default account.
    :raises SmarterConfigurationError: If no account, or more than one, is marked as the default.
    """

    @cache_results(cache_key="smarter.apps.core.account.caching.get_cached_default_account")
    def _get_default_account() -> Account:
        """
        Read the default account from the database.

        The result is cached.

        :returns: The account.
        :raises SmarterConfigurationError: If no account, or more than one, is the default.
        """
        try:
            return Account.objects.get(is_default_account=True)
        except Account.DoesNotExist as e:
            raise SmarterConfigurationError(
                "No default account found. Please ensure an account is marked as the default account."
            ) from e
        except Account.MultipleObjectsReturned as e:
            accounts = Account.objects.filter(is_default_account=True)
            accounts_list = [str(account) for account in accounts]
            raise SmarterConfigurationError(
                f"Multiple default accounts found: {', '.join(accounts_list)}. Please ensure only one account is marked as the default account."
            ) from e

    if invalidate:
        _get_default_account.invalidate()

    return _get_default_account()


@cache_results()
def _get_cached_account_for_user_id(user_id: int, class_name: str = UserProfile.__name__) -> Account:
    """
    Return the account of a user's profile in the default account, or else of their first profile.

    :func:`get_cached_account_for_user` calls it for a user who chose no profile in the web console.

    :param user_id: The user's primary key.
    :param class_name: Part of the cache key: the name of the model whose rows the result depends on.
    :returns: The account.
    :raises Account.DoesNotExist: If the user has no profile.
    """
    user_profiles = UserProfile.objects.filter(user_id=user_id)
    for user_profile in user_profiles:
        if not isinstance(user_profile, UserProfile):
            raise SmarterConfigurationError(f"Expected UserProfile instance, got {type(user_profile)}")
        if user_profile.account.is_default_account:
            logger.debug(
                "retrieving and caching default account %s for user ID %s",
                user_profile.cached_account,
                user_id,
            )
            return user_profile.cached_account  # type: ignore[return-value]
    # If no default account is found, return the first account
    user_profile = user_profiles.first()
    if not user_profile:
        logger.warning("no UserProfile found for user ID %s", user_id)
        raise Account.DoesNotExist()
    account = user_profile.cached_account
    logger.debug(
        "retrieving and caching default account %s for user ID %s",
        account,
        user_id,
    )
    return account  # type: ignore[return-value]


def get_cached_account_for_user(
    invalidate: Optional[bool] = False, user: Optional[Union[User, AnonymousUser]] = None
) -> Account:
    """
    Return the account that a user acts in.

    The first of these that applies is returned:

    1. The Smarter account, for the platform admin.
    2. The account of the profile that the user chose in the web console's user menu, for this request. See
       :meth:`UserProfile.get_selected_object() <smarter.apps.core.account.models.UserProfile.get_selected_object>`.
    3. The default account, if the user belongs to it.
    4. The account of the user's first profile.

    :param invalidate: True to clear the cached account first, e.g. after the user's profiles changed.
    :param user: The user. Any other value, such as an AnonymousUser, has no account.
    :returns: The account.
    :raises Account.DoesNotExist: If ``user`` is not a saved User, or has no profile.

    **Example usage**::

        account = get_cached_account_for_user(user=user)
    """
    if not isinstance(user, User):
        logger.warning("invalid user type: %s", type(user))
        raise Account.DoesNotExist()

    username = getattr(user, "username")
    if username == smarter_settings.platform_admin_username:
        return smarter_cached_objects.smarter_account

    user_id = getattr(user, "id", None)
    if not user_id:
        logger.warning("user has no ID: %s", user)
        raise Account.DoesNotExist()

    # the account of the profile that the user chose in the web console's user menu, if any.
    selected_user_profile = UserProfile.get_selected_object(user_id)
    if selected_user_profile:
        return selected_user_profile.cached_account

    if invalidate:
        _get_cached_account_for_user_id.invalidate(user_id, class_name=UserProfile.__name__)

    return _get_cached_account_for_user_id(user_id, class_name=UserProfile.__name__)


def get_cached_user_for_user_id(invalidate: Optional[bool] = False, user_id: Optional[int] = None) -> User:
    """
    Return the user with a primary key.

    :param invalidate: True to clear the cached user first, e.g. after the user was saved.
    :param user_id: The user's primary key.
    :returns: The user.
    :raises User.DoesNotExist: If there is no such user, or ``user_id`` is None. It is also logged as an error.

    **Example usage**::

        user = get_cached_user_for_user_id(user_id=123)
    """

    @cache_results()
    def _get_user(user_id: int, class_name: str = User.__name__) -> User:
        """
        Read the user from the database.

        The result is cached.

        :param user_id: The user's id.
        :param class_name: The class's name, which is part of the cache key.
        :returns: The user.
        :raises User.DoesNotExist: If there is no such user, which isn't cached.
        """
        try:
            user = User.objects.get(id=user_id)
            logger.debug("retrieving and caching user %s", user)
            return user  # type: ignore[return-value]
        except User.DoesNotExist as e:
            logger.error("user with ID %s does not exist", user_id)
            raise e

    if user_id is None:
        logger.error("user with ID %s does not exist", user_id)
        raise User.DoesNotExist()

    if invalidate:
        _get_user.invalidate(user_id, class_name=User.__name__)

    return _get_user(user_id, class_name=User.__name__)


def get_cached_avatar_url(user_id: int, invalidate: Optional[bool] = False) -> str:
    """
    Return the URL of the image that represents a user in the web console.

    The URL is :attr:`UserProfile.avatar_url <smarter.apps.core.account.models.UserProfile.avatar_url>`: the image that
    the user uploaded, or else the one that the oauth provider supplied, or else the default profile image. The profile
    is the one that the user chose in the web console's user menu, for this request, or else their newest.

    :param user_id: The user's primary key.
    :param invalidate: True to clear the cached URL first, so that the console shows a changed image at once.
    :returns: The image's URL. A user without a profile gets the default profile image.
    """

    @cache_results()
    def _get_avatar_url(user_id: int, class_name: str = UserProfile.__name__) -> str:
        """
        Read the URL from the user's newest profile. The result is cached.

        :param user_id: The user's id.
        :param class_name: The class's name, which is part of the cache key.
        :returns: The URL, which is that of the default image for a user without a profile.
        """
        user_profile = UserProfile.objects.filter(user_id=user_id).order_by("-pk").first()
        if user_profile is None:
            return static(DEFAULT_PROFILE_IMAGE)
        return user_profile.avatar_url

    if invalidate:
        _get_avatar_url.invalidate(user_id, class_name=UserProfile.__name__)

    # the image of the profile that the user chose in the web console's user menu, if any.
    selected_user_profile = UserProfile.get_selected_object(user_id)
    if selected_user_profile:
        return selected_user_profile.avatar_url

    return _get_avatar_url(user_id, class_name=UserProfile.__name__)


def get_cached_user_for_username(invalidate: Optional[bool] = False, username: Optional[str] = None) -> User:
    """
    Return the user with a username.

    :param invalidate: True to clear the cached user first, e.g. after the user was saved.
    :param username: The username. For ``smarter_settings.platform_admin_username``, the result is
        :attr:`SmarterCachedObjects.admin_user`.
    :returns: The user.
    :raises User.DoesNotExist: If there is no such user, or ``username`` is None.
    :raises SmarterConfigurationError: If ``username`` is the platform admin's, and there is no such superuser.

    **Example usage**::

        user = get_cached_user_for_username(username="johndoe")
    """

    @cache_results()
    def _in_memory_user_by_username(username: str, class_name: str = User.__name__) -> User:
        """
        Read the user from the database.

        The result is cached.

        :param username: The username.
        :param class_name: The class's name, which is part of the cache key.
        :returns: The user.
        :raises User.DoesNotExist: If there is no such user, which isn't cached.
        """
        try:
            user = User.objects.get(username=username)
            logger.debug("retrieving and caching user %s", user)
            return user  # type: ignore[return-value]
        except User.DoesNotExist as e:
            logger.debug("user with username %s does not exist", mask_email(username))
            raise e

    if username is None:
        logger.debug("user with username %s does not exist", mask_email(username))
        raise User.DoesNotExist()

    if invalidate:
        _in_memory_user_by_username.invalidate(username, class_name=User.__name__)

    if username == smarter_settings.platform_admin_username:
        return smarter_cached_objects.admin_user

    return _in_memory_user_by_username(username, class_name=User.__name__)


ACCOUNT_ADMIN_USERNAME_SUFFIX = "-admin"
"""
The end of the username that :func:`get_cached_admin_user_for_account` gives the administrator that it creates.

The username is the account number followed by this suffix.
"""


def account_admin_username(account_number: str) -> str:
    """
    Return the username of the admin user that :func:`get_cached_admin_user_for_account` creates for an account.

    :param account_number: The account's number, e.g. ``1234-5678-9012``.
    :returns: The username, e.g. ``1234-5678-9012-admin``.
    """
    retval = f"{account_number}{ACCOUNT_ADMIN_USERNAME_SUFFIX}"
    return retval


def get_cached_admin_user_for_account(account: Account, invalidate: Optional[bool] = False) -> User:
    """
    Return an account's administrator, and create one if the account has none.

    The administrator is the user of the account's oldest profile whose user is staff or a superuser, or that has
    ``is_account_admin``.

    **Side effects:** for an account without an administrator, it creates a user named by
    :func:`account_admin_username`, without a password, and their profile. The user administers this account only, and
    is neither staff nor a superuser. The profile is a test profile if every other profile of the account is one.

    :param account: The account.
    :param invalidate: True to clear the cached administrator first.
    :returns: The administrator.
    :raises User.DoesNotExist: If ``account`` is not an Account.
    :raises Account.DoesNotExist: If the account is not in the database.
    """
    if not isinstance(account, Account):
        raise User.DoesNotExist("Invalid account provided")

    @cache_results()
    def _admin_user_for_account_number(account_number: str, class_name=User.__name__) -> User:
        """
        Read the account's first administrator from the database, or create one.

        The result is cached.

        :param account_number: The account's number.
        :param class_name: The class's name, which is part of the cache key.
        :returns: The administrator.
        :raises Account.DoesNotExist: If there is no such account.
        """
        # reinstantiate the account
        try:
            account = Account.objects.get(account_number=account_number)
        except Account.DoesNotExist as e:
            logger.error(
                "account with number %s does not exist",
                account_number,
            )
            raise e
        user_profile = (
            UserProfile.objects.filter(account=account)
            .filter(Q(user__is_staff=True) | Q(user__is_superuser=True) | Q(is_account_admin=True))
            .select_related("user", "account")
            .order_by("pk")
            .first()
        )
        if user_profile:
            logger.debug("found and cached admin UserProfile %s for account %s", user_profile, account)
            return user_profile.cached_user  # type: ignore[return-value]
        else:
            logger.warning("no admin user found for account %s. Creating new admin user.", account)
            # an account whose every profile is a test profile is a test account, e.g. the end-to-end tests'
            # throwaway account. Its admin is a test profile too, so that its contact's welcome email is sent
            # quietly, rather than to <account>-admin@<root domain>, and the test teardown deletes it.
            account_profiles = UserProfile.objects.filter(account=account)
            has_profiles = account_profiles.exists()
            has_real_profiles = account_profiles.filter(is_test=False).exists()
            is_test_account = has_profiles and not has_real_profiles
            username = account_admin_username(str(account.account_number))
            # the administrator of this account only: UserProfile.is_account_admin. Never a superuser or a
            # staff user, who would administer, or read, other accounts too.
            new_user = User.objects.create(
                username=username,
                email=f"{username}@{smarter_settings.platform_root_domain}",
                is_staff=False,
                is_superuser=False,
                is_active=True,
            )
            user_profile = UserProfile.objects.create(
                name=username, user=new_user, account=account, is_test=is_test_account, is_account_admin=True
            )
            return user_profile.user  # type: ignore[return-value]

    account_number = str(account.account_number)
    if invalidate:
        _admin_user_for_account_number.invalidate(account_number=account_number, class_name=User.__name__)

    return _admin_user_for_account_number(account_number=account_number, class_name=User.__name__)


@deprecated(
    "This function is deprecated and may be removed in a future release. Please use smarter_cached_objects.smarter_admin_user_profile"
)
def get_cached_smarter_admin_user_profile() -> UserProfile:
    """
    Return the profile of the Smarter account's admin.

    Deprecated. Use :attr:`smarter_cached_objects.smarter_admin_user_profile
    <SmarterCachedObjects.smarter_admin_user_profile>`, which this function returns.

    :returns: The profile, or None if the Smarter account has no superuser.
    """
    return smarter_cached_objects.smarter_admin_user_profile


__all__ = [
    "ACCOUNT_ADMIN_USERNAME_SUFFIX",
    "SmarterCachedObjects",
    "account_admin_username",
    "get_cached_account_for_user",
    "get_cached_admin_user_for_account",
    "get_cached_avatar_url",
    "get_cached_default_account",
    "get_cached_smarter_admin_user_profile",
    "get_cached_user_for_user_id",
    "get_cached_user_for_username",
    "smarter_cached_objects",
]
