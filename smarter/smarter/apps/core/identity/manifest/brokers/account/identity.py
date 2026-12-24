"""The Account broker's state, and the Account that it brokers."""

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
    """Its state, and the Account that it brokers."""

    _manifest: Optional[SAMAccount] = None
    _pydantic_model: Type[SAMAccount] = SAMAccount
    _brokered_account: Optional[Account] = None
    _orm_instance: Optional[Account] = None
    _orm_meta_instance: Optional[Account] = None

    def __init__(self, *args, **kwargs) -> None:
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
        In order to disambiguate between the AccountMixin.account.

        (the authenticated account making the request) and the Account
        resource being brokered, we use the term "brokered_account".

        Get the Django ORM `Account` instance associated with this broker.

        :returns: The `Account` instance if set, otherwise None.
        :rtype: Optional[Account]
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
        Set the Django ORM `Account` instance associated with this broker.

        :param value: The `Account` instance to set.
        :type value: Account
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
        """
        Returns a formatted class name string for use in logging, providing a more readable identifier for this broker class.

        :returns: The formatted class name, including the parent class and `SAMAccountBroker()`.
        :rtype: str

        **Example usage**::

            logger.info(broker.formatted_class_name)
        """
        parent_class = super().formatted_class_name
        this_class = f".{type(self).__name__}[{id(self)}]"
        return f"{parent_class}{self.formatted_text(this_class)}"

    @property
    def kind(self) -> str:
        """
        Get the manifest kind for the Smarter API Account.

        :returns: The manifest kind string for the Smarter API Account.
        :rtype: str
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
        if self._brokered_account:
            return str(self._brokered_account.name)
        return None

    @property
    def SerializerClass(self) -> Type[AccountSerializer]:
        """
        Get the Django REST Framework serializer class for the Smarter API Account.

        :returns: The `AccountSerializer` class.
        :rtype: Type[ModelSerializer]
        """
        return AccountSerializer

    def account_by_number(self, account_number: Optional[str], field_name: str) -> Optional[Account]:
        """
        The account that ``parent`` or ``shareScope`` names.

        :param account_number: The account number from the manifest, or None.
        :param field_name: The manifest field, for the error message.
        :returns: The account, or None if the manifest omits the field.
        :raises SAMAccountBrokerError: if no account has that number.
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
    """The Django ORM model that holds the resource's name and owner: :class:`Account`."""

    @property
    def ORMModelClass(self) -> Type[Account]:
        """
        Get the Django ORM model class for the Smarter API Account.

        :returns: The Django ORM `Account` model class.
        :rtype: Type[Account]
        """
        return Account

    @property
    def SAMModelClass(self) -> Type[SAMAccount]:
        """
        Return the Pydantic model class for the broker.

        :return: The Pydantic model class definition for the broker.
        :rtype: Type[SAMAccount]
        """
        return SAMAccount
