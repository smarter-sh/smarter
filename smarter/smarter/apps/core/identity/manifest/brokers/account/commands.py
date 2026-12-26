# pylint: disable=W0718
"""
The commands of the kind ``Account``: what ``smarter apply``, ``get`` and ``describe`` do with an account.

An administrator uses them to create the accounts of an organization, to list those that exist, and to read the settings
of one. Each command is a method of :class:`AccountBrokerCommands`. It receives the HTTP request that the command line
sent, and returns a response, which is recorded in the Smarter Journal.

**Who may do what**

An account is part of the platform's own structure, and whoever could change one could give it access to the resources
of others. ``apply``, ``get`` and ``describe`` are therefore for superusers only. Anyone may get the example manifest.

**What isn't implemented**

``delete`` isn't, because deleting an account would delete its users' profiles, and everything that they own.
``deploy``, ``undeploy`` and ``prompt`` have no meaning for an account.

A command that fails raises a :class:`~smarter.lib.manifest.broker.SAMBrokerError`, which the API converts into an error
response.
"""

import datetime
import traceback
from typing import TYPE_CHECKING

from django.core import serializers

from smarter.apps.core.account.models import Account, User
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

from .common import (
    MAX_RESULTS,
    AccountSerializer,
    SAMAccountBrokerError,
    logger,
)
from .dependencies import (
    AccountBrokerDependencies,
)

if TYPE_CHECKING:
    from django.http import HttpRequest


class AccountBrokerCommands(AccountBrokerDependencies):
    """
    The part of the Account broker that implements the commands of the ``smarter`` command line.

    It extends :class:`~smarter.apps.core.identity.manifest.brokers.account.dependencies.AccountBrokerDependencies`, and
    with it every other part, whose methods it combines.
    :class:`~smarter.apps.core.identity.manifest.brokers.account.SAMAccountBroker`, the class that is registered for the
    kind, adds nothing to it.

    Start with :meth:`apply`, which creates or updates an account, and :meth:`describe`, which returns its manifest.
    """

    def example_manifest(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example of an Account manifest, whose values are all fictitious.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :returns: The journaled response, whose data is the example manifest.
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
                hasStudents=False,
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
        Return the platform's accounts, in the order of their names, up to ``MAX_RESULTS``.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: The command's parameters. ``name`` limits the result to one account, and an annotation selector
            to those that match.
        :returns: The journaled response, with the titles of the columns and one item for each account, or an error
            response if an account cannot be serialized.
        :raises SAMAccountBrokerError: If the request has no authenticated user.
        :raises SAMBrokerPermissionError: If the user is not a superuser.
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
        Create the account that the manifest describes, or update it if it exists.

        The manifest's values are copied onto the ``Account``, which is saved. Read-only fields, such as ``id`` and
        ``created_at``, are excluded, and the account's number is applied separately, by ``apply_account_number()``. The
        tags are set after the account is saved, because they are rows that refer to it. Finally, the account's cached
        copies are discarded.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :returns: The journaled response, whose data identifies the account by API version, kind and name.
        :raises SAMAccountBrokerError: If the request has no authenticated user, or the manifest's account number is
            refused.
        :raises SAMBrokerPermissionError: If the user is not a superuser.
        :raises SAMBrokerNotReadyError: If the broker has no manifest.
        :raises SAMBrokerError: If the account cannot be saved.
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
        Raise an exception, because an account cannot be prompted.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the manifest of an existing account.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :returns: The journaled response, whose data is the account's manifest, including its status.
        :raises SAMAccountBrokerError: If the request has no authenticated user.
        :raises SAMBrokerPermissionError: If the user is not a superuser.
        :raises SAMBrokerNotFoundError: If no account has the name.
        :raises SAMBrokerError: If the manifest cannot be built.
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
        Raise an exception, because an account cannot be deleted with a manifest.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.delete.__name__)
        raise SAMBrokerNotImplementedError(message="Delete not implemented", thing=self.kind, command=command)

    def deploy(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Raise an exception, because an account cannot be deployed.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError(message="Deploy not implemented", thing=self.kind, command=command)

    def undeploy(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Raise an exception, because an account cannot be undeployed.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug("called")
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError(message="Undeploy not implemented", thing=self.kind, command=command)

    def logs(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return empty logs, because an account has none.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :returns: The journaled response, whose logs are an empty string.
        """
        logger.debug("called")
        return self.json_response_logs()
