# pylint: disable=W0718
"""
Conversion between an Account manifest and the ``Account`` model, in both directions.

A person who writes a manifest and the database describe the same account differently. The person writes ``companyName``
and refers to the account above by its number, because that is what they know. The database has a column
``company_name``, and refers to the other account by a foreign key. The broker needs both forms.

- **From the manifest to the model**, for ``smarter apply``: :meth:`~AccountBrokerConversion.manifest_to_django_orm`
  returns the model's fields. For example, ``parent: "1234-5678-9012"`` becomes ``{"parent": <Account>}``.
- **From the model to the manifest**, for ``smarter describe``: :attr:`~AccountBrokerConversion.manifest` builds the
  manifest of an existing account.

**Rules**

- A manifest that ``smarter describe`` returned can be applied again. An address or telephone field that is empty in the
  database is null in the manifest. The country, language, timezone and currency can't be null in a manifest, so an empty
  one is described, and then saved, as the default that Smarter uses for it.
- An account is cached by its id, its name and its number. :meth:`~AccountBrokerConversion.cache_invalidations` discards
  all three after a change.
"""

from typing import Optional

from django.core import serializers
from django.db.models import Q

from smarter.apps.core.account import validators
from smarter.apps.core.account.models import Account, UserProfile
from smarter.apps.core.identity.manifest.models.account.metadata import (
    SAMAccountMetadata,
)
from smarter.apps.core.identity.manifest.models.account.model import SAMAccount
from smarter.apps.core.identity.manifest.models.account.spec import (
    SAMAccountSpec,
    SAMAccountSpecConfig,
)
from smarter.apps.core.identity.manifest.models.account.status import SAMAccountStatus
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.common.utils.decorators import camel_case
from smarter.lib import json, logging
from smarter.lib.manifest.broker import (
    SAMBrokerNotFoundError,
    SAMBrokerNotReadyError,
)
from smarter.lib.typing import SmarterDictType, required

from .common import (
    SAMAccountBrokerError,
    logger,
)
from .identity import (
    AccountBrokerIdentity,
)


class AccountBrokerConversion(AccountBrokerIdentity):
    """
    The part of the Account broker that converts between an Account manifest and an ``Account``.

    It extends :class:`~smarter.apps.core.identity.manifest.brokers.account.identity.AccountBrokerIdentity`, which finds
    the account. Start with :attr:`manifest`, which the commands use whether the request contained a manifest or only a
    name.

    :meth:`manifest_to_django_orm` and :meth:`django_orm_to_manifest_dict` are the two directions of the conversion.
    :meth:`cache_invalidations` must run after every change, because accounts are cached by id, by name and by number.
    """

    @property
    def manifest(self) -> Optional[SAMAccount]:
        """
        The Account manifest, or None if there is neither manifest data nor an existing account.

        It is built once, and then kept:

        1. If the request contains a manifest, it is validated and returned.
        2. Otherwise, the manifest is built from :attr:`brokered_account`. An empty address or telephone field is null.

        :raises SAMAccountBrokerError: If the stored manifest is not a ``SAMAccount``.
        :raises pydantic.ValidationError: If the request's manifest is not valid.
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMAccount):
                raise SAMAccountBrokerError(
                    message=f"Invalid manifest type for {self.kind} broker: {type(self._manifest)}",
                    thing=self.kind,
                    command=SmarterJournalCliCommands.APPLY,
                )
            return self._manifest
        # 1.) prioritize the client's manifest data if available. if it was provided
        #     in the request body then this is the authoritative source.
        if self.manifest_data is not None:
            self._manifest = SAMAccount.model_validate(self.manifest_sections)
            logger.debug(
                "initialized %s from manifest data: %s",
                type(self._manifest).__name__,
                json.dumps(self._manifest.model_dump(), indent=4),
            )
            return self._manifest
        # 2.) next, (and only if there is no manifest data) try to initialize
        #     from existing Account model if available
        elif self.brokered_account:
            account_number = str(self.brokered_account.account_number)
            status = SAMAccountStatus(
                adminAccount=self.administrator_username(self.brokered_account),
                recordLocator=self.brokered_account.record_locator,
                created=required(self.brokered_account.created_at, "account.created_at"),
                modified=required(self.brokered_account.updated_at, "account.updated_at"),
            )
            metadata = SAMAccountMetadata(
                name=str(self.brokered_account.name) or account_number.replace(" ", "_"),
                description=self.brokered_account.description or self.brokered_account.company_name,
                version=self.brokered_account.version,
                tags=self.brokered_account.tags_list,
                accountNumber=self.brokered_account.account_number,
                annotations=self.brokered_account.annotations,
            )
            config = SAMAccountSpecConfig(
                companyName=self.brokered_account.company_name,
                phoneNumber=self.brokered_account.phone_number,
                address1=self.brokered_account.address1,
                address2=self.brokered_account.address2,
                city=self.brokered_account.city,
                state=self.brokered_account.state,
                postalCode=self.brokered_account.postal_code,
                country=self.brokered_account.country or validators.ACCOUNT_DEFAULT_COUNTRY,
                language=self.brokered_account.language or validators.ACCOUNT_DEFAULT_LANGUAGE,
                timezone=self.brokered_account.timezone or validators.ACCOUNT_DEFAULT_TIMEZONE,
                currency=self.brokered_account.currency or validators.ACCOUNT_DEFAULT_CURRENCY,
                parent=self.related_account_number(self.brokered_account.parent_id),  # type: ignore[attr-defined]
                shareScope=self.related_account_number(self.brokered_account.share_scope_id),  # type: ignore[attr-defined]
                useSharedResources=self.brokered_account.use_shared_resources,
                hasStudents=self.brokered_account.has_students,
            )
            self._manifest = SAMAccount(
                apiVersion=self.api_version,
                kind=self.kind,
                metadata=metadata,
                spec=SAMAccountSpec(config=config),
                status=status,
            )
            logger.debug(
                "initialized %s from Account ORM model %s: %s",
                type(self._manifest).__name__,
                self.brokered_account,
                serializers.serialize("json", [self.brokered_account]),
            )
            return self._manifest
        else:
            logger.debug("could not be initialized")
        return self._manifest

    ###########################################################################
    # Transformation methods
    ###########################################################################
    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest into the fields of an ``Account``.

        The account numbers in ``parent`` and ``shareScope`` are replaced by the accounts that they identify. The result
        also contains fields that ``apply()`` must not write, such as ``account_number``, which it removes.

        :returns: The fields' values, by their snake_case names.
        :raises SAMAccountBrokerError: If the manifest is missing or of another kind, or ``parent`` or ``shareScope``
            names an account that does not exist.
        :raises SAMBrokerNotReadyError: If the broker has no account, or no user profile.
        """
        if not isinstance(self.manifest, SAMAccount):
            raise SAMAccountBrokerError(
                message=f"Invalid manifest type for {self.kind} broker: {type(self.manifest)}",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        metadata = super().manifest_to_django_orm()
        config_dump = self.manifest.spec.config.model_dump()
        config_dump = self.to_snake_case(config_dump)
        if not isinstance(config_dump, dict):
            raise SAMAccountBrokerError(
                message=f"Invalid config dump for {self.kind} manifest: {config_dump}",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        if self.brokered_account is None:
            raise SAMBrokerNotReadyError(
                f"Account not set for {self.kind} broker. Cannot apply.",
                thing=self.thing,
                command=SmarterJournalCliCommands.APPLY,
            )
        if self.manifest is None:
            raise SAMBrokerNotReadyError(
                f"Manifest not set for {self.kind} broker. Cannot apply.",
                thing=self.thing,
                command=SmarterJournalCliCommands.APPLY,
            )
        # the account tree's fields are account numbers in the manifest, and accounts in the model.
        parent_account_number = config_dump.pop("parent", None)
        share_scope_account_number = config_dump.pop("share_scope", None)
        parent = self.account_by_number(parent_account_number, "parent")
        share_scope = self.account_by_number(share_scope_account_number, "shareScope")
        # Convert tags (list[str]) to set for TaggableManager compatibility
        return {
            **metadata,
            "account": self.brokered_account,
            **config_dump,
            "parent": parent,
            "share_scope": share_scope,
        }

    @staticmethod
    def administrator_username(account: Account) -> Optional[str]:
        """
        Return the username of an account's administrator, for the manifest's ``status.adminAccount``.

        Unlike :meth:`UserProfile.admin_for_account() <smarter.apps.core.account.models.UserProfile.admin_for_account>`,
        it only reads: describing an account without an administrator doesn't create one.

        :param account: The account.
        :returns: The username of the administrator with the lowest id, or None if there is none.
        """
        is_administrator = Q(is_account_admin=True) | Q(user__is_staff=True)
        administrators = UserProfile.objects.filter(is_administrator, account=account).order_by("user__id")
        username = administrators.values_list("user__username", flat=True).first()
        return username

    @staticmethod
    def related_account_number(account_id: Optional[int]) -> Optional[str]:
        """
        Return the account number with which a manifest refers to a related account.

        :param account_id: The primary key of the ``parent`` or ``share_scope`` account, or None.
        :returns: The account's number, or None if there is no such account.
        """
        if account_id is None:
            return None
        account = Account.get_cached_object(pk=account_id)
        if account is None:
            return None
        return account.account_number

    @camel_case()
    def django_orm_to_manifest_dict(self) -> SmarterDictType:
        """
        Return the account's manifest as a dictionary with camelCase keys, which ``describe()`` sends to the client.

        :returns: The manifest's sections, by key.
        :raises SAMBrokerNotFoundError: If the account does not exist, or has no manifest.
        """
        if self.brokered_account is None:
            raise SAMBrokerNotFoundError(
                f"Account not set for {self.kind} broker. Cannot describe.",
                thing=self.thing,
                command=SmarterJournalCliCommands.DESCRIBE,
            )
        if self.manifest is None:
            raise SAMBrokerNotFoundError(
                f"Manifest not set for {self.kind} broker. Cannot describe.",
                thing=self.thing,
                command=SmarterJournalCliCommands.DESCRIBE,
            )
        return self.manifest.model_dump()

    @property
    def orm_instance(self) -> Optional[Account]:
        """
        The account's database row, or None if the broker has no name or no account has it.

        It is looked up by name, through the cache, and then kept. A missing account is logged at DEBUG, because the
        caller decides whether that is an error.
        """
        if self._orm_instance:
            return self._orm_instance
        if self.orm_meta_instance:
            self._orm_instance = self.orm_meta_instance  # type: ignore
            return self._orm_instance

        # DEBUG: commands such as example-manifest and json-schema need no name. The
        # commands that do need one fail with their own error.
        if not self.name:
            logger.debug(
                "no name, so there is no %s instance to retrieve",
                Account.__name__,
            )
            return None

        try:
            logger.debug(
                "attempting to retrieve %s instance for user=%s, name=%s",
                Account.__name__,
                self.user,
                self.name,
            )
            self._orm_instance = Account.get_cached_object(name=self.name)
            if self._orm_instance:
                logger.debug(
                    "retrieved %s instance: %s",
                    Account.__name__,
                    serializers.serialize("json", [self._orm_instance]),  # type: ignore[list-item]
                )
            else:
                logger.debug(
                    "no %s instance found for name: %s",
                    Account.__name__,
                    self.name,
                )
            return self._orm_instance
        except Account.DoesNotExist:
            # DEBUG: the caller decides whether a missing Account is an error, e.g. describe
            # answers 404.
            logger.debug(
                "%s instance does not exist for account=%s, name=%s",
                Account.__name__,
                self.account,
                self.name,
            )
            return None

    def orm_meta_instance_setter(self) -> None:
        """
        Set the broker's metadata instance, which for this kind is the ``Account`` itself.

        It overrides the base method, which looks for a resource by its owner, because an account has none. The account
        that :attr:`orm_instance` already found is reused, and otherwise it is looked up by name. If it does not exist,
        or the lookup fails, the reason is logged, and the metadata instance remains unset.
        """
        if self._orm_instance:
            logger.debug(
                "ORM instance is already set. Setting ORM meta instance to ORM instance.",
            )
            self._orm_meta_instance = self._orm_instance  # type: ignore
            return

        if not self.name:
            logger.debug(
                "name is not set. Cannot retrieve ORM meta instance for %s.",
                Account.__name__,
            )
            return

        self._orm_meta_instance = None
        try:
            self._orm_meta_instance = Account.get_cached_object(name=self.name)
        except Account.DoesNotExist:
            logger.warning(
                "ORM meta instance does not exist for account=%s, name=%s",
                self.account,
                self.name,
            )
        except Exception as e:
            logger.error(
                "unexpected error retrieving ORM meta instance for account=%s, name=%s: %s",
                self.account,
                self.name,
                e,
            )

    def cache_invalidations(self) -> None:
        """
        Discard the cached copies of the account, after it has changed.

        The account is cached separately by primary key, by name and by account number, so each is discarded, and so is
        the cached profile of an account that has users. The base method then sends the signal that invalidates the
        caches of other apps.
        """
        logger.debug("called.", prefix_format=logging.SmarterFormattedText.BOLD_DARK_BLUE)
        Account.get_cached_object(invalidate=True, pk=self.brokered_account.id)  # type: ignore
        # brokered_account is retrieved by name, which is cached separately from pk.
        Account.get_cached_object(invalidate=True, name=self.brokered_account.name)  # type: ignore
        Account.get_cached_object(invalidate=True, account_number=self.brokered_account.account_number)  # type: ignore
        # only an account with members has a cached profile. get_cached_object() would otherwise find an
        # administrator for a new, empty account, and create one.
        if UserProfile.objects.filter(account=self.brokered_account).exists():
            UserProfile.get_cached_object(invalidate=True, account=self.brokered_account)
        return super().cache_invalidations()
