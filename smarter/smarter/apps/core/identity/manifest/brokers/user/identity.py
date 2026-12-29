"""
The first part of the User broker: which user a command is about.

Two people are involved in every command: the one who sends it, and the one whom it is about. When an administrator
describes Maria, the broker must not confuse the administrator's permissions with hers. The names keep the two apart:

- ``user`` and ``user_profile``, which every broker inherits, belong to the person who sent the command.
- ``brokered_user`` and ``brokered_user_profile`` belong to Maria.

:class:`UserBrokerIdentity` finds Maria's user by her username, and her profile in the account of whoever sent the
command. It also tells the abstract broker which Django model, Pydantic model and serializer belong to the kind
``User``. The other modules of the broker build on it.
"""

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
    """
    The part of the User broker that finds the user and their profile, and names the classes that represent one.

    It extends :class:`~smarter.apps.core.manifest.broker.AbstractBroker` directly, and is the base of the broker's
    other parts. ``deployable`` is True, so the command line offers ``deploy`` and ``undeploy`` for users, which
    activate and deactivate one.

    Start with :attr:`brokered_user`, which looks up the user by username. :attr:`brokered_user_profile` depends on it,
    and is None until ``brokered_user`` has been read or set. Each is kept for the rest of the request.
    """

    _manifest: Optional[SAMUser] = None
    _pydantic_model: Type[SAMUser] = SAMUser
    deployable = True
    _account_contact: Optional[AccountContact] = None
    _brokered_user: Optional[User] = None
    _brokered_user_profile: Optional[UserProfile] = None
    _orm_instance: Optional[User] = None
    _orm_meta_instance: Optional[User] = None

    def __init__(self, *args, **kwargs) -> None:
        """
        Initialize the broker, and log at DEBUG whether it is ready.

        :param args: The positional arguments of :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.
        :param kwargs: Its keyword arguments, e.g. ``name`` or ``manifest``.
        """
        super().__init__(*args, **kwargs)
        logger.debug(
            "broker for %s %s is %s.",
            self.kind,
            self.name,
            self.ready_state,
        )

    @property
    def lookup_username(self) -> Optional[str]:
        """
        The username by which the broker finds an existing user, or None if the broker has no name.

        It is the ``metadata.username`` of a manifest, with which ``apply()`` also creates the user, so that applying
        the manifest again finds the same user, even if ``metadata.name`` is different. A command that receives only a
        name, such as ``smarter describe user maria``, uses the name.
        """
        if not self.name:
            return None
        if isinstance(self._manifest, SAMUser):
            return self._manifest.metadata.username
        metadata = self.manifest_metadata
        if metadata is not None:
            username = metadata.get("username")
            if username:
                return str(username)
        return self.name

    @property
    def brokered_user(self) -> Optional[User]:
        """
        The user that the manifest describes, or None if they do not exist yet or the broker has no name.

        It is not the same as ``user``, the authenticated user who made the request. The user is looked up by
        :attr:`lookup_username`, and kept once found.
        """
        if self._brokered_user:
            return self._brokered_user
        username = self.lookup_username
        if username is None:
            logger.debug(
                "brokered user name is not set. Cannot retrieve User.",
            )
            return None
        try:
            self._brokered_user = User.objects.get(username=username)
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
        Set the user that the broker manages, for example to a new one that ``apply()`` is about to save.

        :param value: The user, or None.
        """
        self._brokered_user = value
        logger.debug(
            "set User: %s",
            value,
        )

    @property
    def brokered_user_profile(self) -> Optional[UserProfile]:
        """
        The profile of the user that the manifest describes, in the account of whoever made the request.

        It is not the same as ``user_profile``, the profile of the user who made the request. If the user does not
        belong to that account, a superuser receives the user's oldest profile in any account instead, and anyone else
        receives None.

        It is also None until :attr:`brokered_user` has been read or set.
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
        Set the profile of the user that the broker manages, and with it :attr:`brokered_user`.

        :param value: The profile, whose ``user`` becomes the brokered user.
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
        The account contact with the brokered user's email address, or None if there is none.

        An ``AccountContact`` is a person to whom Smarter sends an account's emails. The contact is looked up in the
        account of whoever made the request, and kept once found.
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
        """The username of the user that the manifest describes, or None if they do not exist yet."""
        return self.brokered_user.username if self.brokered_user else None

    @property
    def SerializerClass(self) -> Type[UserSerializer]:
        """The serializer of the rows that ``get`` returns, ``UserSerializer``."""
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
        """The name of the broker's class and the id of the instance, formatted for log messages."""
        parent_class = super().formatted_class_name
        this_class = f".{type(self).__name__}[{id(self)}]"
        return f"{parent_class}{self.formatted_text(this_class)}"

    @property
    def kind(self) -> str:
        """The SAM kind that the broker handles, ``User``."""
        return MANIFEST_KIND

    @property
    def name(self) -> Optional[str]:
        """The user's name, or None if neither the manifest, the request nor a known user supplies one."""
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
    """The Django model that holds the name of a user, :class:`User` itself.

    A user has no owner.
    """

    @property
    def ORMModelClass(self) -> Type[User]:
        """The Django model of a user, ``User``."""
        return User

    @property
    def SAMModelClass(self) -> Type[SAMUser]:
        """The Pydantic model of a User manifest, ``SAMUser``."""
        return SAMUser
