"""
The first part of the Account broker: which account a command is about.

Two accounts are involved in every command, and confusing them would be a serious mistake. A superuser who belongs to
the account ``smarter`` runs ``smarter describe account biology_101``. The names keep the two apart:

- ``account``, which every broker inherits, is the account of the user who sent the command, here ``smarter``.
- ``brokered_account`` is the account that the command is about, here ``biology_101``.

:class:`AccountBrokerIdentity` finds the latter by its name. It also tells the abstract broker which Django model,
Pydantic model and serializer belong to the kind ``Account``. The other modules of the broker build on it.
"""

from typing import Optional, Type

from smarter.apps.core.account.models import Account
from smarter.apps.core.identity.manifest.models.account.const import MANIFEST_KIND
from smarter.apps.core.identity.manifest.models.account.model import SAMAccount
from smarter.apps.core.identity.signals import broker_ready
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.manifest.broker import AbstractBroker

from .common import (
    AccountSerializer,
    SAMAccountBrokerError,
    logger,
)


class AccountBrokerIdentity(AbstractBroker[Account, Account]):
    """
    The part of the Account broker that finds the account, and names the classes that represent one.

    It extends :class:`~smarter.apps.core.manifest.broker.AbstractBroker` directly, and is the base of the broker's
    other parts. An account is its own metadata model, so both type arguments are ``Account``.

    Start with :attr:`brokered_account`, which looks up the account by :attr:`name` and keeps it for the rest of the
    request. :meth:`account_by_number` finds any other account to which the manifest refers.
    """

    _manifest: Optional[SAMAccount] = None
    _pydantic_model: Type[SAMAccount] = SAMAccount
    _brokered_account: Optional[Account] = None
    _orm_instance: Optional[Account] = None
    _orm_meta_instance: Optional[Account] = None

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

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def brokered_account(self) -> Optional[Account]:
        """
        The account that the manifest describes, or None if it does not exist yet or the broker has no name.

        It is not the same as ``account``, which is the account of the user who made the request. The account is looked
        up by :attr:`name`, through the cache, and kept once it is found.
        """
        if self._brokered_account:
            return self._brokered_account

        if not self.name:
            logger.debug("no name provided, cannot retrieve Account.")
            return None

        try:
            self._brokered_account = Account.get_cached_object(name=self.name)
            logger.debug(
                "initialized existing Account: %s",
                self._brokered_account,
            )
        except Account.DoesNotExist:
            logger.debug("no existing Account found with name: %s", self.name)
            self._brokered_account = None
        return self._brokered_account

    @brokered_account.setter
    def brokered_account(self, value: Account) -> None:
        """
        Set the account that the broker manages, for example to a new one that ``apply()`` is about to save.

        :param value: The account.
        """
        self._brokered_account = value
        logger.debug("set to Account: %s", self._brokered_account)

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
        """The SAM kind that the broker handles, ``Account``."""
        return MANIFEST_KIND

    @property
    def name(self) -> Optional[str]:
        """The account's name, or None if neither the manifest, the request nor a known account supplies one."""
        retval = super().name
        if retval:
            return retval
        if self._brokered_account:
            return str(self._brokered_account.name)
        return None

    @property
    def SerializerClass(self) -> Type[AccountSerializer]:
        """The serializer of the rows that ``get`` returns, ``AccountSerializer``."""
        return AccountSerializer

    def account_by_number(self, account_number: Optional[str], field_name: str) -> Optional[Account]:
        """
        Return the account to which the manifest's ``parent`` or ``shareScope`` refers.

        :param account_number: The account number in the manifest, or None.
        :param field_name: The name of the manifest's field, which the error reports.
        :returns: The account, or None if the manifest omits the field.
        :raises SAMAccountBrokerError: If no account has the number.
        """
        if account_number is None:
            return None
        account = Account.objects.filter(account_number=account_number).first()
        if account is None:
            raise SAMAccountBrokerError(
                message=f"{field_name}: no account has the number {account_number}.",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        return account

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    ORMMetaModelClass = Account
    """The Django model that holds the name of an account, :class:`Account` itself.

    An account has no owner.
    """

    @property
    def ORMModelClass(self) -> Type[Account]:
        """The Django model of an account, :class:`~smarter.apps.core.account.models.Account`."""
        return Account

    @property
    def SAMModelClass(self) -> Type[SAMAccount]:
        """The Pydantic model of an Account manifest, ``SAMAccount``."""
        return SAMAccount
