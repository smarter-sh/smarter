# pylint: disable=W0613
"""A helper class that provides setters/getters for account and user."""

from functools import cached_property
from typing import Optional, Union

from django.contrib.auth.models import AnonymousUser
from django.http import HttpRequest
from rest_framework.exceptions import AuthenticationFailed

from smarter.apps.core.account.caching import get_cached_account_for_user
from smarter.apps.core.account.models import (
    Account,
    User,
    UserProfile,
    user_administers_account,
)
from smarter.apps.core.account.serializers import (
    AccountMiniSerializer,
    UserMiniSerializer,
    UserProfileSerializer,
)
from smarter.apps.core.platform.api.token_authentication import (
    SmarterAnonymousUser,
    SmarterTokenAuthentication,
)
from smarter.common.exceptions import SmarterBusinessRuleViolationError
from smarter.common.mixins import SmarterHelperMixin
from smarter.lib import logging
from smarter.lib.django import waffle

UserType = Union[AnonymousUser, User, None]
AccountNumberType = Optional[str]
ApiTokenType = Optional[bytes]


# pylint: disable=W0613
def should_log(level):
    """Check if logging should be done based on the waffle switch."""
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.ACCOUNT_MIXIN_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


def _first_instance_of(args: tuple, cls: type):
    """
    Return the first positional argument that is an instance of a class.

    :param args: The positional arguments.
    :param cls: The class.
    :returns: The first argument that is an instance of ``cls``, or None.
    """
    for arg in args:
        if isinstance(arg, cls):
            return arg
    return None


def _find_request(args: tuple, kwargs: dict):
    """
    Return the request among a constructor's arguments.

    :param args: The positional arguments. The first one whose type's name contains ``request`` is the request.
    :param kwargs: The keyword arguments, whose ``request``, when it is set, takes priority.
    :returns: The request, or None.
    """
    request = kwargs.get("request")
    if request:
        return request
    for arg in args:
        type_name = str(type(arg)).lower()
        if "request" in type_name:
            return arg
    return None


def _resolve_argument(value, name: str, cls: type, args: tuple, kwargs: dict):
    """
    Return a constructor's argument, looking for it in the keyword arguments, then in the positional ones.

    :param value: The value of the named parameter.
    :param name: The name of the keyword argument to look for when ``value`` is not set.
    :param cls: The class of the positional argument to look for when neither is set.
    :param args: The positional arguments.
    :param kwargs: The keyword arguments.
    :returns: The first of these that is set, or None.
    """
    if not value:
        value = kwargs.get(name, None)
    if not value:
        value = _first_instance_of(args, cls)
    return value


def _api_token_and_user_from_request(request, api_token: ApiTokenType, user: UserType) -> tuple[ApiTokenType, UserType]:
    """
    Read the API token in a request's ``Authorization`` header, or else the request's user.

    :param request: The request.
    :param api_token: The API token found so far, or None.
    :param user: The user found so far, or None.
    :returns: The API token and the user. The request's token replaces ``api_token``; without a token, the
        request's authenticated user replaces ``user``, and is None if it is not a :class:`User`.
    """
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Token "):
        token = auth_header.split("Token ")[1].encode()
        if token:
            api_token = token
    if not api_token and hasattr(request, "user") and not isinstance(request.user, AnonymousUser):
        user = request.user  # type: ignore[union-attr]
        if not isinstance(user, User):
            user = None
    return api_token, user


class AccountMixin(SmarterHelperMixin):
    """
    Provides consistent initialization and short-lived caching of the.

    ``account``, ``user``, and ``user_profile`` properties using various sources,
    such as direct arguments, request objects, or API tokens. Also handles
    API token authentication when a request object with an Authorization
    header is provided.

    Initialization priority:

    1. API token authentication if provided.
    2. Explicit ``account_number``, ``account``, or ``user`` arguments.
    3. Request object (from ``kwargs`` or positional args), extracting user and account info.
    4. Lazy loading from existing ``user`` or ``user_profile``.
    5. User and Account parameters passed directly to the constructor.

    :param args: Positional arguments, may include a request object.
    :param account_number: Unique account identifier (optional).
    :type account_number: str or None
    :param account: Account instance (optional).
    :type account: Account or None
    :param user: Django user instance (optional).
    :type user: AnonymousUser, User, or None
    :param api_token: API token for authentication (optional).
    :type api_token: bytes or None
    :param kwargs: Additional keyword arguments, may include ``request``.

    The constructor attempts to resolve and cache the account and user information,
    logging relevant events and warnings if data cannot be resolved.
    """

    __slots__ = ("_account", "_user", "_user_profile", "_am_ready")

    def __init__(
        self,
        *args,
        user: UserType = None,
        account: Optional[Account] = None,
        user_profile: Optional[UserProfile] = None,
        account_number: AccountNumberType = None,
        api_token: ApiTokenType = None,
        **kwargs,
    ):

        self._account: Optional[Account] = None
        self._user: UserType = None
        self._user_profile: Optional[UserProfile] = None
        self._am_ready: bool = False
        super().__init__(*args, **kwargs)

        # ---------------------------------------------------------------------
        # Initial resolution of parameters, taking into consideration that
        # they may be passed in via args or kwargs.
        # ---------------------------------------------------------------------
        request = _find_request(args, kwargs)
        user = _resolve_argument(user, "user", User, args, kwargs)
        account = _resolve_argument(account, "account", Account, args, kwargs)
        user_profile = _resolve_argument(user_profile, "user_profile", UserProfile, args, kwargs)
        api_token = api_token or kwargs.get("api_token", None)

        if isinstance(account_number, str):
            account = Account.get_cached_object(account_number=account_number)

        # ---------------------------------------------------------------------
        # Process the request object if available. We're looking for any of
        # - API token in the Authorization header
        # - user in the request object
        # A named url's account number is resolved by SmarterRequestMixin.url_account_number.
        # ---------------------------------------------------------------------
        if request is not None:
            api_token, user = _api_token_and_user_from_request(request, api_token, user)

        # ---------------------------------------------------------------------
        # Final initialization based on priority order
        # ---------------------------------------------------------------------
        if isinstance(api_token, bytes):
            AccountMixin.authenticate(self, api_token, request=request)
        else:
            self._am_set_identity(user_profile, user, account)

        self._am_log_ready_status()

    def __str__(self) -> str:
        """
        Returns a string representation of the instance, naming its concrete class.

        :return: String representation of the instance.
        :rtype: str
        """
        return f"{self.__class__.__name__}[{id(self)}](user_profile={self.user_profile})"

    def __repr__(self) -> str:
        """
        Returns the developer representation of the instance, which is the same as :meth:`__str__`.

        :return: Developer representation of the instance.
        :rtype: str
        """
        return self.__str__()

    def __bool__(self) -> bool:
        """
        Returns True if the AccountMixin is am_ready to be used.

        :return: True if the AccountMixin is am_ready to be used.
        :rtype: bool
        """
        return self.am_ready

    def __hash__(self) -> int:
        """
        Returns the hash of the user_profile.

        :return: Hash of the user_profile.
        :rtype: int
        """
        return hash(self.user_profile)

    def __eq__(self, other: object) -> bool:
        """
        Returns True if both instances have the same user_profile.

        :param other: The object to compare to.
        :type other: object
        :return: True if the user_profile is the same, or ``NotImplemented`` if
            ``other`` is not an :class:`AccountMixin`.
        :rtype: bool
        """
        if not isinstance(other, AccountMixin):
            return NotImplemented
        return self.user_profile == other.user_profile

    def init(self, *args, **kwargs) -> None:
        """
        An optional method that can be called after initialization to perform any additional setup.

        This is separate from __init__ to allow for more flexible initialization patterns.

        :param args: Positional arguments passed to the init method.
        :param kwargs: Keyword arguments passed to the init method.
        :return: None
        """
        if not self.am_ready:
            user = kwargs.get("user", None)
            account = kwargs.get("account", None)
            user_profile = kwargs.get("user_profile", None)
            self._am_set_identity(user_profile, user, account)
            self._am_log_ready_status()

    def _am_set_identity(
        self,
        user_profile: Optional[UserProfile],
        user: UserType,
        account: Optional[Account],
    ) -> None:
        """
        Set the user profile, the user or the account, whichever of them the arguments allow, in that order.

        :param user_profile: The user profile, which takes priority, or None.
        :param user: The user, or None. With an account, it selects the user's profile in that account.
        :param account: The account, or None.
        """
        if user_profile:
            self.user_profile = user_profile
        elif user and account:
            self.user_profile = UserProfile.get_cached_object(user=user, account=account)  # type: ignore
        elif user and not self.user:
            self.user = user
        elif account and not self.account:
            self.account = account

    def setup(self, *args, **kwargs) -> None:
        """
        This method is called by Django views during initialization.

        It attempts to resolve the account and user information from the request object if it hasn't already been set.

        :param args: Positional arguments passed to the view.
        :param kwargs: Keyword arguments passed to the view, may include 'request'.
        :return: The result of the superclass setup method.
        :rtype: None
        """
        if not self.am_ready:
            self.init(*args, **kwargs)

    @cached_property
    def _am_formatted_class_name(self) -> str:
        """Returns the logger prefix for the class.

        It never changes, so it is built once.
        """
        class_name = f"{__name__}.{AccountMixin.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def account(self) -> Optional[Account]:
        """
        Returns the account for the current user.

        Handle
        lazy instantiation from user or user_profile.

        :return: The account for the current user.
        :rtype: Account or None
        """
        try:
            if self._account:
                return self._account
            if isinstance(self._user_profile, UserProfile):
                self._account = self._user_profile.account
                return self._account
            if self._user:
                try:
                    self._account = get_cached_account_for_user(invalidate=False, user=self._user)
                except Account.DoesNotExist as e:
                    logger.error(
                        "could not find an account for user %s during lazy loading. This should not happen.",
                        self._user,
                    )
                    raise SmarterBusinessRuleViolationError(
                        f"Could not find an account for user {self._user} during lazy loading."
                    ) from e
                except Account.MultipleObjectsReturned:
                    logger.info(
                        "found multiple accounts for user %s during lazy loading. Cannot lazily initialize account from UserProfile.",
                        self._user,
                    )
                    return (
                        self._account
                    )  # if there are multiple accounts then we're unable to lazily set from UserProfile

                # get_cached_account_for_user() finds an account only for a User.
                if self._account and isinstance(self._user, User):
                    try:
                        self._user_profile = UserProfile.get_cached_object(user=self._user, account=self._account)
                        self._am_ready = True
                        self._am_log_ready_status()
                    except UserProfile.DoesNotExist as e:
                        logger.error(
                            "could not find a user_profile for user %s and account %s during lazy loading. This should not happen.",
                            self._user,
                            self._account,
                        )
                        raise SmarterBusinessRuleViolationError(
                            f"Could not find a user_profile for user {self._user} and account {self._account} during lazy loading."
                        ) from e
                return self._account
            return None
        except AttributeError as e:
            logger.error(
                "AccountMixin appears to be only partially initialized: %s",
                e,
                exc_info=True,
            )
            return None
        # pylint: disable=broad-except
        except Exception as e:
            logger.error(
                "encountered an error while trying to resolve account: %s",
                e,
                exc_info=True,
            )
            return None

    @account.setter
    def account(self, account: Optional[Account]):
        """
        Set the account for the current user.

        Handle
        management of user_profile.
        """
        if isinstance(self._account, Account) and account is not None:
            raise SmarterBusinessRuleViolationError(f"Account is already set to {self._account}. It is now immutable.")
        self._account = account
        self._user_profile = None
        if not account:
            return

        if self.user:
            # If the user is already set, then we need to verify that the user is part of the account
            # by attempting to fetch the user_profile.
            try:
                self._user_profile = UserProfile.get_cached_object(invalidate=False, user=self.user, account=account)  # type: ignore[arg-type]
                self._am_ready = True
                self._am_log_ready_status()
            except UserProfile.DoesNotExist as e:
                raise SmarterBusinessRuleViolationError(
                    f"User {self._user} is not associated with the account {account.account_number}."
                ) from e
            # this should actually happen.
            if not self._user_profile:
                raise SmarterBusinessRuleViolationError(
                    f"User {self._user} is not associated with the account {self._account.account_number if isinstance(self._account, Account) else "unknown account"}."
                )

    @property
    def account_number(self) -> AccountNumberType:
        """
        A helper function to get the account number from the account.

        :return: The account number for the current account.
        :rtype: str or None
        """
        return self._account.account_number if self._account else None

    @account_number.setter
    def account_number(self, account_number: AccountNumberType):
        """
        A helper function to set the account from the account_number.

        :param account_number: The account number to set the account from.
        :type account_number: str or None
        :return: None
        :rtype: None
        """
        if isinstance(self._account, Account):
            raise SmarterBusinessRuleViolationError(f"Account is already set to {self._account}. It is now immutable.")
        if not account_number:
            self._account = None
            self._user_profile = None
            return
        account = Account.get_cached_object(account_number=account_number)
        if isinstance(account, Account):
            self._account = account

    @property
    def user(self) -> UserType:
        """
        Returns the user.

        Handle lazy instantiation from user_profile or account.

        :return: The user.
        :rtype: User or None
        """
        try:
            if self._user:
                return self._user

            if self._user_profile:
                self._user = self._user_profile.user
            return self._user
        except AttributeError as e:
            logger.error(
                "AccountMixin appears to be only partially initialized: %s",
                e,
                exc_info=True,
            )
            return None
        # pylint: disable=broad-except
        except Exception as e:
            logger.error(
                "encountered an error while trying to resolve user: %s",
                e,
                exc_info=True,
            )
            return None

    @user.setter
    def user(self, user: UserType):
        """
        Set the user.

        :param user: The user to set.
        :type user: User or None
        :return: None
        :rtype: None
        """
        if isinstance(self._user, User):
            raise SmarterBusinessRuleViolationError(f"User is already set to {self._user}. It is now immutable.")
        self._user = user
        if not user:
            self._account = None
            self._user_profile = None
            return
        if not isinstance(user, User):
            # an AnonymousUser has no UserProfile.
            raise SmarterBusinessRuleViolationError(f"User {self._user} does not belong to any account.")
        try:
            self._user_profile = UserProfile.get_cached_object(user=user)
            self._am_ready = True
            self._am_log_ready_status()
        except UserProfile.DoesNotExist as e:
            raise SmarterBusinessRuleViolationError(f"User {self._user} does not belong to any account.") from e
        except UserProfile.MultipleObjectsReturned:
            logger.info(
                "found multiple user_profiles for user %s during lazy loading. Cannot lazily initialize user_profile from User.",
                self._user,
            )

    @property
    def user_profile(self) -> Optional[UserProfile]:
        """
        Returns the user_profile for the current user.

        Handle
        lazy instantiation from user or account.

        :return: The user_profile for the current user.
        :rtype: UserProfile or None
        """
        try:
            if self._user_profile:
                self._am_ready = True
                return self._user_profile
            # note that we have to use property references here in order to trigger
            # the property setters.
            if self._account and isinstance(self._user, User):
                try:
                    self._user_profile = UserProfile.get_cached_object(user=self._user, account=self._account)
                    self._am_ready = True
                    self._am_log_ready_status()
                    return self._user_profile
                except UserProfile.DoesNotExist as e:
                    raise SmarterBusinessRuleViolationError(
                        f"User {self._user} does not belong to the account {self._account.account_number}."
                    ) from e
            if isinstance(self._user, User):
                self._user_profile = UserProfile.get_cached_object(user=self._user)
                self._am_ready = True
                self._am_log_ready_status()
            if self._user_profile:
                self._am_ready = True
                self._am_log_ready_status()
            return self._user_profile
        except AttributeError as e:
            logger.error(
                "AccountMixin appears to be only partially initialized: %s",
                e,
                exc_info=True,
            )
            return None
        # pylint: disable=broad-except
        except Exception as e:
            logger.error(
                "encountered an error while trying to resolve user_profile: %s",
                e,
                exc_info=True,
            )
            return None

    @user_profile.setter
    def user_profile(self, user_profile: Optional[UserProfile]):
        """
        Set the user_profile for the current user.

        If we're unsetting the user_profile,
        then leave the user and account as they are. But if we're setting the user_profile,
        then set the user and account as well.

        :param user_profile: The user_profile to set.
        :type user_profile: UserProfile or None
        :return: None
        :rtype: None
        """
        if isinstance(self._user_profile, UserProfile):
            raise SmarterBusinessRuleViolationError(
                f"UserProfile is already set to {self._user_profile}. It is now immutable."
            )
        self._user_profile = user_profile
        if not self._user_profile:
            self._user = None
            self._account = None
        else:
            self._user = self._user_profile.user
            self._account = self._user_profile.account
            self._am_ready = True
            self._am_log_ready_status()

    @property
    def administers_account(self) -> bool:
        """
        Whether the current user administers the current account: manages every resource in it.

        See :func:`~smarter.apps.core.account.models.user_profile.user_administers_account`.

        :returns: True if the current user may manage every resource of the current account.
        """
        user_profile = self.user_profile
        if not isinstance(user_profile, UserProfile):
            user_profile = None
        retval = user_administers_account(self.user, user_profile)
        return retval

    @property
    def am_ready(self) -> bool:
        """
        Returns True if the AccountMixin is am_ready to be used.

        This is a convenience property that checks if the account and user
        are initialized. AccountMixin is considered am_ready if:
        - self.user is an instance of User
        - self.user_profile is an instance of UserProfile
        - self.account is an instance of Account

        :return: True if the AccountMixin is am_ready to be used.
        :rtype: bool
        """
        if getattr(self, "_am_ready", False):
            return True
        try:
            if not super().ready:
                return False
            if not isinstance(self.user_profile, UserProfile):
                return False
            if not isinstance(self.user, User):
                self._user = self.user_profile.cached_user
            if not isinstance(self.account, Account):
                self._account = self.user_profile.cached_account
            self._am_ready = True
            self._am_log_ready_status()
            return self._am_ready
        except AttributeError as e:
            logger.error(
                "AccountMixin appears to be only partially initialized. This is a bug: %s",
                e,
                exc_info=True,
            )
            return False
        # pylint: disable=broad-except
        except Exception as e:
            logger.error(
                "encountered an error while checking am_ready state. This is a bug: %s",
                e,
                exc_info=True,
            )
            return False

    @property
    def _am_ready_state(self) -> str:
        """
        Returns a string representation of the AccountMixin am_ready state.

        :return: String representation of the AccountMixin am_ready state.
        :rtype: str
        """
        if self.am_ready:
            return self.formatted_state_ready
        else:
            return self.formatted_state_not_ready

    @property
    def ready_state(self) -> str:
        """Returns a string representation of the am_ready state."""
        if self.am_ready:
            return self.formatted_state_ready
        else:
            return self.formatted_state_not_ready

    @property
    def is_authenticated(self) -> bool:
        """Returns True if the user is authenticated and is associated with an Account."""
        # use the properties, which lazily resolve the account and user_profile from the user
        user = self.user
        if not user:
            return False
        return user.is_authenticated and bool(self.account) and bool(self.user_profile)

    def to_json(self):
        """Returns a JSON representation of the account, user, and user_profile."""
        return self.sorted_dict(
            {
                "am_ready": self.am_ready,
                "account": AccountMiniSerializer(self.account).data if self.account else None,
                "user": UserMiniSerializer(self.user).data if self.user else None,
                "userProfile": UserProfileSerializer(self.user_profile).data if self.user_profile else None,
            }
        )

    def authenticate(self, api_token: bytes, request: Optional[HttpRequest] = None) -> bool:
        """
        Authenticate the user using the provided API token.

        The api_token will have been generated by the SmarterTokenAuthentication class and passed
        by the caller in the Authorization header of the request, e.g. ``Authorization: Token <api_token>``.

        When the request is given, a token that was already authenticated for it, e.g. by
        :class:`~smarter.apps.core.drf.middleware.SmarterTokenAuthenticationMiddleware`, is not
        authenticated again. See :meth:`SmarterTokenAuthentication.authenticate_for_request()
        <smarter.apps.core.platform.api.token_authentication.SmarterTokenAuthentication.authenticate_for_request>`.

        :param api_token: The API token to authenticate with.
        :param request: The request that carries the token, if there is one.
        :returns: True if authentication was successful, False otherwise.
        """
        if self.is_authenticated:
            return True
        if not isinstance(api_token, bytes):
            logger.warning(
                "invalid api_token type: %s. Expected bytes.",
                type(api_token),
            )
            return False
        try:
            user, _ = SmarterTokenAuthentication.authenticate_for_request(request, api_token)
            self._user = user
            self._account = None
            self._user_profile = None
            return True
        except AuthenticationFailed:
            self._user = SmarterAnonymousUser()
            self._account = None
            self._user_profile = None
            logger.warning("failed to authenticate user from API token")
        return False

    def log_ready_status(self):
        """Logs the ready status of the view, building the message only when it will be logged."""
        if logger.should_log(logging.INFO):
            logger.info("is %s", self.ready_state)

    def _am_log_ready_status(self):
        """
        Logs the am_ready status of the AccountMixin.

        It runs from every setter, often several times per request, so the message, which reads
        the ready state, is only built when it will be logged.
        """
        if logger.should_log(logging.INFO):
            logger.info("is %s", self._am_ready_state)
