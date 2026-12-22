# pylint: disable=W0718
"""The Account broker's conversion between an Account manifest and the Django ORM."""

from typing import Optional

from django.core import serializers

from smarter.apps.core.account.manifest.brokers.account.common import (
    SAMAccountBrokerError,
    logger,
)
from smarter.apps.core.account.manifest.brokers.account.identity import (
    AccountBrokerIdentity,
)
from smarter.apps.core.account.manifest.models.account.metadata import (
    SAMAccountMetadata,
)
from smarter.apps.core.account.manifest.models.account.model import SAMAccount
from smarter.apps.core.account.manifest.models.account.spec import (
    SAMAccountSpec,
    SAMAccountSpecConfig,
)
from smarter.apps.core.account.manifest.models.account.status import SAMAccountStatus
from smarter.apps.core.account.models import Account, UserProfile
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.common.utils.decorators import camel_case
from smarter.lib import json, logging
from smarter.lib.manifest.broker import (
    SAMBrokerNotFoundError,
    SAMBrokerNotReadyError,
)
from smarter.lib.typing import SmarterDictType, required


class AccountBrokerConversion(AccountBrokerIdentity):
    """Converting between an Account manifest and the Django ORM."""

    @property
    def manifest(self) -> Optional[SAMAccount]:
        """
        Get the manifest for the Smarter API Account as a Pydantic model.

        :returns: A `SAMAccount` Pydantic model instance representing the Smarter API Account manifest, or None if not initialized.

        .. note::

            The top-level manifest model (`SAMAccount`) must be explicitly initialized with manifest data, typically using ``**data`` from the client's manifest data.

        .. tip::

            Child models within the manifest are automatically cascade-initialized by Pydantic, passing ``**data`` to each child's constructor.

        .. warning::

            If the manifest data or its metadata is missing, or if the account is not set, the manifest will not be initialized and None may be returned or an exception raised.

        **Example usage**::

            # Access the manifest property
            manifest = broker.manifest
            if manifest:
                print(manifest.apiVersion, manifest.kind)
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
                adminAccount=account_number,
                recordLocator=self.brokered_account.record_locator,
                created=required(self.brokered_account.created_at, "account.created_at"),
                modified=required(self.brokered_account.updated_at, "account.updated_at"),
            )
            metadata = SAMAccountMetadata(
                name=str(self.brokered_account.name) or account_number.replace(" ", "_"),
                description=self.brokered_account.company_name,
                version=self.brokered_account.version,
                tags=self.brokered_account.tags_list,
                accountNumber=self.brokered_account.account_number,
                annotations=self.brokered_account.annotations,
            )
            config = SAMAccountSpecConfig(
                companyName=self.brokered_account.company_name or "missing company name",
                phoneNumber=self.brokered_account.phone_number or "missing phone number",
                address1=self.brokered_account.address1 or "missing address1",
                address2=self.brokered_account.address2 or "missing address2",
                city=self.brokered_account.city or "missing city",
                state=self.brokered_account.state or "missing state",
                postalCode=self.brokered_account.postal_code or "missing postal code",
                country=self.brokered_account.country or "US",
                language=self.brokered_account.language or "en-US",
                timezone=self.brokered_account.timezone or "America/New_York",
                currency=self.brokered_account.currency or "USD",
                parent=self.related_account_number(self.brokered_account.parent_id),  # type: ignore[attr-defined]
                shareScope=self.related_account_number(self.brokered_account.share_scope_id),  # type: ignore[attr-defined]
                useSharedResources=self.brokered_account.use_shared_resources,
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
        """Transform the Smarter API Account manifest into a Django ORM model."""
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
    def related_account_number(account_id: Optional[int]) -> Optional[str]:
        """
        The account number of ``parent`` or ``share_scope``, for a manifest.

        :param account_id: The related account's id, or None.
        :returns: Its account number, or None.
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
        Converts a Django ORM `Account` model instance into a Pydantic-compatible Smarter API Account manifest dictionary.

        :returns: Dictionary formatted for Pydantic model consumption, suitable for serialization and API responses.
        :rtype: dict

        :raises SAMBrokerNotReadyError: If the broker's account is not set.
        :raises SAMAccountBrokerError: If the account data is invalid or cannot be converted.

        .. note::

            The output uses camelCase keys for compatibility with Pydantic models and API consumers.

        **Example usage**::

            manifest_dict = broker.django_orm_to_manifest_dict()
            print(manifest_dict["apiVersion"], manifest_dict["kind"])

        .. seealso::

            - :meth:`manifest_to_django_orm`
            - :class:`SAMAccount`
            - :class:`Account`

        .. versionchanged:: 1.0.0
            Method now ensures camelCase conversion and excludes the primary key field.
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
        Return the Django ORM model instance for the broker.

        :return: The Django ORM model instance for the broker.
        :rtype: Optional[TimestampedModel]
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
        """Override of parent method to initialize the Django ORM meta model instance for the broker."""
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
        Handle broker specific cache invalidation logic.

        Invalidates
        the cache for the `Account` and `UserProfile` models.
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
