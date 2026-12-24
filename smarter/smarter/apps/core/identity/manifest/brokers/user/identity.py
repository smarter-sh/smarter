"""The User broker's state, and the User that it brokers, with the user's profile and account contact."""

from typing import Optional, Type

from smarter.apps.core.account.models import (
    AccountContact,
    User,
    UserProfile,
)
from smarter.apps.core.account.serializers import UserSerializer
from smarter.apps.core.identity.manifest.models.user.const import MANIFEST_KIND
from smarter.apps.core.identity.manifest.models.user.model import SAMUser
from smarter.apps.core.identity.signals import broker_ready
from smarter.apps.core.manifest.broker import AbstractBroker

from .common import (
    logger,
)


class UserBrokerIdentity(AbstractBroker[User, User]):
    """Its state, and the User that it brokers: the user, the user's profile and account contact."""

    _manifest: Optional[SAMUser] = None
    _pydantic_model: Type[SAMUser] = SAMUser
    deployable = True
    _account_contact: Optional[AccountContact] = None
    _brokered_user: Optional[User] = None
    _brokered_user_profile: Optional[UserProfile] = None
    _orm_instance: Optional[User] = None
    _orm_meta_instance: Optional[User] = None

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        logger.debug(
            "broker for %s %s is %s.",
            self.kind,
            self.name,
            self.ready_state,
        )

    @property
    def brokered_user(self) -> Optional[User]:
        """
        In order to disambiguate between the AccountMixin.user.

        (the authenticated user making the request) and the User
        resource being brokered, we use the term "brokered_user".

        Retrieve the `User` model instance associated with the current broker.

        :returns: A `User` instance if found, otherwise `None`.

        .. note::

           - This property returns `None` if the user is not set.
           - If no matching `User` exists for the broker's username, `None` is returned.

        **Example usage:**

        .. code-block:: python

            user = broker.brokered_user
            if user:
                print(user.first_name, user.last_name, user.email)

        See Also:
              - :class:`smarter.apps.core.account.models.User`
        """
        if self._brokered_user:
            return self._brokered_user
        if self.name is None:
            logger.debug(
                "brokered user name is not set. Cannot retrieve User.",
            )
            return None
        try:
            self._brokered_user = User.objects.get(username=self._name)
            logger.debug(
                "initialized existing User: %s",
                self.name,
            )
        except User.DoesNotExist:
            logger.debug(
                "User does not exist: %s",
                self.name,
            )
        return self._brokered_user

    @brokered_user.setter
    def brokered_user(self, value: Optional[User]) -> None:
        """
        Set the `User` model instance for the current broker.

        :param value: A `User` instance to associate with the broker.

          Example usage:

          .. code-block:: python
              broker.brokered_user = user_instance

          See Also:
              - :class:`smarter.apps.core.account.models.User`
        """
        self._brokered_user = value
        logger.debug(
            "set User: %s",
            value,
        )

    @property
    def brokered_user_profile(self) -> Optional[UserProfile]:
        """
        The UserProfile associated with the brokered user.

        This disambiguates
        between the AccountMixin.user_profile (the profile of the authenticated
        user making the request) and the UserProfile resource being brokered.

        Retrieve the `UserProfile` model instance associated with the current brokered user.

        :returns: A `UserProfile` instance if found, otherwise `None`.

        .. note::

           - This property returns `None` if the brokered user is not set.
           - If no matching `UserProfile` exists for the brokered user and account, `None` is returned.

        **Example usage:**

        .. code-block:: python

              profile = broker.brokered_user_profile
                if profile:
                    print(profile.name, profile.description)

        See Also:
              - :class:`smarter.apps.core.account.models.UserProfile`
        """
        if self._brokered_user_profile:
            return self._brokered_user_profile
        if not self._brokered_user:
            logger.debug(
                "brokered user is not set. Cannot retrieve UserProfile.",
            )
            return None

        try:
            self._brokered_user_profile = UserProfile.get_cached_object(user=self.brokered_user, account=self.account)  # type: ignore
            logger.debug(
                "initialized existing UserProfile: %s",
                self._brokered_user_profile,
            )
        except UserProfile.DoesNotExist:
            # a superuser sees a user of any account, e.g. one whose User manifest lists only an organization's
            # departments, and not the account of the superuser who applied it.
            if isinstance(self.user, User) and self.user.is_superuser:
                profiles = UserProfile.objects.filter(user=self.brokered_user).order_by("pk")
                self._brokered_user_profile = profiles.first()
            if self._brokered_user_profile is None:
                logger.warning(
                    "UserProfile does not exist for user: %s and account: %s",
                    self.brokered_user,
                    self.account,
                )
        return self._brokered_user_profile

    @brokered_user_profile.setter
    def brokered_user_profile(self, value: UserProfile) -> None:
        """
        Set the `UserProfile` model instance for the current brokered user.

        :param value: A `UserProfile` instance to associate with the brokered user.

        **Example usage:**

        .. code-block:: python

              broker.brokered_user_profile = profile_instance

        See Also:

           - :class:`smarter.apps.core.account.models.UserProfile`
        """
        self._brokered_user_profile = value
        logger.debug(
            "set UserProfile: %s",
            value,
        )
        self._brokered_user = value.user
        logger.debug(
            "set brokered User: %s from UserProfile",
            value.user,
        )

    @property
    def account_contact(self) -> Optional[AccountContact]:
        """
        Retrieve the `AccountContact` associated with the current authenticated user and account.

        :returns: An `AccountContact` instance if found, otherwise `None`.

        .. note::

           - This property returns `None` if the user is not set or not authenticated.
           - If no matching `AccountContact` exists for the user's email and account, `None` is returned.

        **Example usage:**

        .. code-block:: python

           contact = broker.account_contact
           if contact:
               print(contact.first_name, contact.last_name, contact.email)

        See Also:

           - :class:`smarter.apps.core.account.models.AccountContact`
           - :class:`smarter.apps.core.account.models.User`
           - :class:`smarter.apps.core.account.models.Account`
        """
        if self._account_contact:
            return self._account_contact
        if not self.brokered_user:
            return None
        if not self.brokered_user.is_authenticated:
            return None
        try:
            self._account_contact = AccountContact.objects.get(account=self.account, email=self.brokered_user.email)
        except AccountContact.DoesNotExist:
            pass
        return self._account_contact

    @property
    def username(self) -> Optional[str]:
        """
        Return the username of the current user, if available.

        :returns: The username as a string, or `None` if the user is not set.

        **Example usage:**

        .. code-block:: python

           username = broker.username
           if username:
               print(f"Current user: {username}")

        See Also:

           - :class:`smarter.apps.core.account.models.User`
        """
        return self.brokered_user.username if self.brokered_user else None

    @property
    def SerializerClass(self) -> Type[UserSerializer]:
        """
        Return the serializer class associated with the Smarter API User.

        :returns: The `UserSerializer` class.

        **Example usage:**

        .. code-block:: python

           serializer_cls = broker.SerializerClass
           serializer = serializer_cls(instance=user_instance)

        .. seealso::

           - :class:`smarter.apps.core.account.serializers.UserSerializer`
        """
        return UserSerializer

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def ready(self) -> bool:
        """
        Return True if the broker is ready, as the abstract broker decides, and send ``broker_ready`` the first time.

        :returns: True if the broker is ready.
        """
        if not super().ready:
            return False
        self.send_broker_ready(broker_ready)
        return True

    @property
    def formatted_class_name(self) -> str:
        """
        Return a formatted class name string for logging and diagnostics.

        :returns: A string representing the fully qualified class name, including the parent class.

        **Example usage:**

        .. code-block:: python

           logger.info(broker.formatted_class_name)
        """
        parent_class = super().formatted_class_name
        this_class = f".{type(self).__name__}[{id(self)}]"
        return f"{parent_class}{self.formatted_text(this_class)}"

    @property
    def kind(self) -> str:
        """
        Return the manifest kind string for the Smarter API User.

        :returns: The manifest kind as a string (e.g., ``"User"``).

        **Example usage:**

        .. code-block:: python

           if broker.kind == "User":
               print("This broker handles User manifests.")
        """
        return MANIFEST_KIND

    @property
    def name(self) -> Optional[str]:
        """
        Get the name of the Smarter API Account.

        :returns: The name of the Smarter API Account, or None if not set.
        :rtype: Optional[str]
        """
        retval = super().name
        if retval:
            return retval
        if self._brokered_user:
            return str(self._brokered_user.username)
        return None

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    ORMMetaModelClass = User
    """The Django ORM model that holds the resource's name and owner: :class:`User`."""

    @property
    def ORMModelClass(self) -> Type[User]:
        """
        Return the model class associated with the Smarter API User.

        :returns: The `User` model class.

        **Example usage:**

        .. code-block:: python

           model_cls = broker.ORMModelClass
           user_instance = model_cls.objects.get(username="example_user")

        .. seealso::

           - :class:`smarter.apps.core.account.models.User`
        """
        return User

    @property
    def SAMModelClass(self) -> Type[SAMUser]:
        """
        Return the Pydantic model class for the broker.

        :return: The Pydantic model class definition for the broker.
        :rtype: Type[SAMUser]
        """
        return SAMUser
