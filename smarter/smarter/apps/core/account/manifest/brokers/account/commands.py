# pylint: disable=W0718
"""The smarter cli's commands for Accounts: apply, get, describe, delete, and those that Accounts refuse."""

import datetime
import traceback
from typing import TYPE_CHECKING

from django.core import serializers

from smarter.apps.core.account.manifest.brokers.account.common import (
    MAX_RESULTS,
    AccountSerializer,
    SAMAccountBrokerError,
    logger,
)
from smarter.apps.core.account.manifest.brokers.account.dependencies import (
    AccountBrokerDependencies,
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
from smarter.apps.core.account.models import Account, User
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.lib import json
from smarter.lib.manifest.broker import (
    SAMBrokerError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerNotReadyError,
)
from smarter.lib.manifest.enum import (
    SAMKeys,
    SAMMetadataKeys,
    SCLIResponseGet,
    SCLIResponseGetData,
)
from smarter.lib.typing import SmarterDictType

if TYPE_CHECKING:
    from django.http import HttpRequest


class AccountBrokerCommands(AccountBrokerDependencies):
    """The smarter cli's commands for Accounts."""

    def example_manifest(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example manifest for the Smarter API Account.

        :returns: A JSON response containing an example Smarter API Account manifest.
        :rtype: SmarterJournaledJsonResponse

        See Also:

            - :class:`SAMAccount`
            - :class:`SAMAccountMetadata`
            - :class:`SAMAccountSpec`
            - :class:`SAMKeys`
            - :class:`SAMMetadataKeys`
            - :class:`SAMAccountSpecKeys`
        """
        command = SmarterJournalCliCommands(self.example_manifest.__name__)
        logger.debug("called")

        metadata = SAMAccountMetadata(
            name="example_account",
            description="An example Smarter API manifest for an Account",
            version="0.1.0",
            tags=["example"],
            annotations={},
            accountNumber="123456789",
        )
        spec = SAMAccountSpec(
            config=SAMAccountSpecConfig(
                companyName="Example Company Inc.",
                parent=None,
                shareScope=None,
                useSharedResources=True,
                phoneNumber="555-123-4567",
                address1="123 Example St.",
                address2="Suite 100",
                city="Exampleville",
                state="EX",
                postalCode="12345",
                country="US",
                language="en-US",
                timezone="America/New_York",
                currency="USD",
            )
        )
        status = SAMAccountStatus(
            adminAccount="123456789",
            recordLocator="abc123",
            created=datetime.datetime(2024, 1, 1, 0, 0, 0, tzinfo=datetime.timezone.utc),
            modified=datetime.datetime(2024, 1, 2, 0, 0, 0, tzinfo=datetime.timezone.utc),
        )
        manifest = SAMAccount(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=metadata,
            spec=spec,
            status=status,
        )
        return self.json_response_ok(command=command, data=manifest.model_dump())

    def get(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Get the manifest(s) for the Smarter API Account.

        :param request: The HTTP request object.
        :type request: "HttpRequest"
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.

        :returns: A JSON response containing the Smarter API Account manifest(s).
        :rtype: SmarterJournaledJsonResponse

        :raises SAMBrokerNotReadyError: If the broker's account is not set.
        :raises SAMAccountBrokerError: If there is an error retrieving or serializing the account data.
        """
        # name: str = None, all_objects: bool = False, tags: str = None
        command = SmarterJournalCliCommands(self.get.__name__)
        logger.debug("called")
        items: list[SmarterDictType] = []

        if not isinstance(self.user, User):
            raise SAMAccountBrokerError(
                message="User not set for broker. Cannot get.",
                thing=self.kind,
                command=command,
            )

        self.constrain_to_superuser(command)

        name = self.clean_cli_param(
            param=kwargs.get(SAMMetadataKeys.NAME.value, None),
            param_name="name",
            url=self.smarter_build_absolute_uri(request),
        )

        # returns Optional[list[dict[str, str]]]:
        # [
        #     {"name": "name", "type": "CharField"},
        #     {"name": "accountNumber", "type": "CharField"},
        #     {"name": "companyName", "type": "CharField"},
        #     {"name": "createdAt", "type": "DateTimeField"},
        #     {"name": "updatedAt", "type": "DateTimeField"},
        # ]
        model_titles = self.get_model_titles(serializer=AccountSerializer())

        accounts = Account.objects.all()
        if name:
            accounts = accounts.filter(name=name)
        accounts = self.filter_by_annotation_selector(accounts, kwargs)

        for account in accounts.order_by("name")[:MAX_RESULTS]:
            try:
                logger.debug("processing Account: %s", account)
                model_dump = AccountSerializer(account).data
                camel_cased_model_dump = self.to_camel_case(model_dump)
                items.append(camel_cased_model_dump)
            except Exception as e:
                logger.error("Error in %s: %s", command, e)
                return self.json_response_err(command=command, e=e)
        data = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMMetadataKeys.NAME.value: name,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: kwargs,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: model_titles,
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Applies the manifest by copying its data to the Django ORM `Account` model and saving the model to the database.

        .. note::

            tags are handled separately because they are of type TaggableManager and
            require a different method to set them.

        :param request: The HTTP request object.
        :type request: "HttpRequest"
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.

        :returns: A JSON response indicating the result of the apply operation.
        :rtype: SmarterJournaledJsonResponse

        :raises SAMBrokerNotReadyError: If the broker's account is not set.
        :raises SAMBrokerError: If an error occurs during the apply process.

        .. caution::

            Fields that are not editable (such as ``id``, ``created_at``, ``updated_at``, and ``account_number``) are removed from the data before saving.

        **Example usage**::

            response = broker.apply(request)
            print(response.status_code, response.data)

        .. seealso::

            - :meth:`manifest_to_django_orm`
            - :meth:`django_orm_to_manifest_dict`
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.apply.__name__)

        if not isinstance(self.user, User):
            raise SAMAccountBrokerError(
                message="User not set for broker. Cannot apply.",
                thing=self.kind,
                command=command,
            )

        self.constrain_to_superuser(command)

        readonly_fields = ["id", "created_at", "updated_at", "account_number", "tags"]

        if not self.manifest:
            raise SAMBrokerNotReadyError(
                f"Manifest not set for {self.kind} broker. Cannot apply.",
                thing=self.thing,
                command=command,
            )
        brokered_account = self.brokered_account
        if brokered_account is None:
            brokered_account = Account()
            self.brokered_account = brokered_account
        self.apply_account_number(brokered_account, command)
        try:
            data = self.manifest_to_django_orm()
            tags = data.get("tags", [])
            for field in readonly_fields:
                logger.debug(
                    "Removing readonly field %s from data for %s",
                    field,
                    self.kind,
                )
                data.pop(field, None)
            for key, value in data.items():
                setattr(brokered_account, key, value)
                logger.debug("Setting %s to %s", key, value)
            logger.debug(
                "Saving %s: %s",
                brokered_account,
                serializers.serialize("json", [brokered_account]),
            )
            brokered_account.save()
            brokered_account.tags.set(tags)
            tags = set(self.manifest.metadata.tags) if self.manifest.metadata.tags else set()
            brokered_account.tags.set(tags)
            brokered_account.refresh_from_db()
            logger.debug(
                "Saved %s with ID %s: %s",
                brokered_account,
                brokered_account.id,
                serializers.serialize("json", [brokered_account]),
            )
        except Exception as e:
            tb = traceback.format_exc()
            raise SAMBrokerError(message=f"Error in {command}: {e}\n{tb}", thing=self.kind, command=command) from e
        self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.command_result())

    def prompt(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Prompt functionality is not implemented for the Smarter API Account.

        :param request: The HTTP request object.
        :type request: "HttpRequest"
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.

        :raises SAMBrokerNotImplementedError: Always raised to indicate that prompt is not implemented.

        :returns: A JSON response indicating that prompt is not implemented.
        :rtype: SmarterJournaledJsonResponse
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Describe the manifest for the Smarter API Account.

        :param request: The HTTP request object.
        :type request: "HttpRequest"
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.

        :raises SAMBrokerNotReadyError: Raised when no account is found.

        :returns: A JSON response with the manifest description.
        :rtype: SmarterJournaledJsonResponse
        """
        command = SmarterJournalCliCommands(self.describe.__name__)
        logger.debug("called for %s", self.name)

        if not isinstance(self.user, User):
            raise SAMAccountBrokerError(
                message="User not set for broker. Cannot describe.",
                thing=self.kind,
                command=command,
            )

        self.constrain_to_superuser(command)

        if not self.brokered_account:
            raise SAMBrokerNotFoundError(message="No account found", thing=self.kind, command=command)

        try:
            data = self.django_orm_to_manifest_dict()
            logger.debug(
                "returning manifest for %s: %s",
                self.name,
                json.dumps(data, indent=4),
            )
            return self.json_response_ok(command=command, data=data)
        except Exception as e:
            raise SAMBrokerError(message=f"Error in {command}: {str(e)}", thing=self.kind, command=command) from e

    def delete(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        .. attention::

            Delete functionality is not implemented for the Smarter API Account.

        :param request: The HTTP request object.
        :type request: "HttpRequest"
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.

        :raises SAMBrokerNotImplementedError: Always raised to indicate that delete is not implemented.

        :returns: A JSON response indicating that delete is not implemented.
        :rtype: SmarterJournaledJsonResponse
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.delete.__name__)
        raise SAMBrokerNotImplementedError(message="Delete not implemented", thing=self.kind, command=command)

    def deploy(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        .. attention::

            Deploy functionality is not implemented for the Smarter API Account.

        :param request: The HTTP request object.
        :type request: "HttpRequest"
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.

        :raises SAMBrokerNotImplementedError: Always raised to indicate that deploy is not implemented.

        :returns: A JSON response indicating that deploy is not implemented.
        :rtype: SmarterJournaledJsonResponse
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError(message="Deploy not implemented", thing=self.kind, command=command)

    def undeploy(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        .. attention::

            Undeploy functionality is not implemented for the Smarter API Account.

        :param request: The HTTP request object.
        :type request: "HttpRequest"
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.

        :raises SAMBrokerNotImplementedError: Always raised to indicate that undeploy is not implemented.

        :returns: A JSON response indicating that undeploy is not implemented.
        :rtype: SmarterJournaledJsonResponse
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(message="Undeploy not implemented", thing=self.kind, command=command)

    def logs(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return a logs response whose logs are empty: an Account keeps none.

        :param request: The HTTP request object.
        :type request: "HttpRequest"
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.

        :returns: A successful response whose logs are empty.
        :rtype: SmarterJournaledJsonResponse
        """
        logger.debug("called")
        return self.json_response_logs()
