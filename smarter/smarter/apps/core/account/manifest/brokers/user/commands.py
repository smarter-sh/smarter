# pylint: disable=W0718
"""The smarter cli's commands for Users: apply, get, describe, delete, and those that Users refuse."""

import datetime
from typing import TYPE_CHECKING, Optional

from django.db import transaction

from smarter.apps.core.account.manifest.brokers.user.common import (
    SAMUserBrokerError,
    logger,
)
from smarter.apps.core.account.manifest.brokers.user.dependencies import (
    UserBrokerDependencies,
)
from smarter.apps.core.account.manifest.models.user.metadata import SAMUserMetadata
from smarter.apps.core.account.manifest.models.user.model import SAMUser
from smarter.apps.core.account.manifest.models.user.spec import (
    SAMUserSpec,
    SAMUserSpecConfig,
)
from smarter.apps.core.account.manifest.models.user.status import SAMUserStatus
from smarter.apps.core.account.models import (
    User,
    UserProfile,
)
from smarter.apps.core.account.serializers import UserSerializer
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.lib.manifest.broker import (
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


class UserBrokerCommands(UserBrokerDependencies):
    """The smarter cli's commands for Users."""

    def example_manifest(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the SAM `User` model associated with the Smarter API User manifest.

        :returns: a dict representing the SAM `User` model.

        .. seealso::

           - :class:`smarter.apps.core.account.models.User`
           - :meth:`django_orm_to_manifest_dict`
        """
        command = SmarterJournalCliCommands(self.example_manifest.__name__)
        logger.debug("called")
        # placeholder values, rather than a description of a real user, such as the smarter admin,
        # whose email and account number would otherwise be published in the example.
        manifest = SAMUser(
            apiVersion=self.api_version,
            kind=self.kind,
            metadata=SAMUserMetadata(
                name="example_user",
                description="An example Smarter API manifest for a User",
                version="1.0.0",
                tags=["example"],
                annotations={},
                username="example_user",
            ),
            spec=SAMUserSpec(
                config=SAMUserSpecConfig(
                    firstName="Example",
                    lastName="User",
                    email="example.user@example.com",
                    isStaff=False,
                    isActive=True,
                    passwordSecret=None,
                ),
                accounts=None,
            ),
            status=SAMUserStatus(
                account_number="1234-5678-9012",
                username="example_user",
                recordLocator="user-example",
                created=datetime.datetime(2024, 1, 1, 0, 0, 0, tzinfo=datetime.timezone.utc),
                modified=datetime.datetime(2024, 1, 2, 0, 0, 0, tzinfo=datetime.timezone.utc),
            ),
        )
        return self.json_response_ok(command=command, data=manifest.model_dump())

    def get(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Retrieve Smarter API User manifests as a list of serialized Pydantic models.

        :param request: The Django `HttpRequest` object.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments, including optional filter parameters.

        :returns: A `SmarterJournaledJsonResponse` containing a list of user manifests and metadata.

        .. note::

           If a username is provided in `kwargs`, only manifests for that user are returned; otherwise, all manifests for the account are listed.

        :raises: :class:`SAMUserBrokerError`
           If serialization fails for any user

        **Example usage:**

        .. code-block:: python

           response = broker.get(request, name="alice")
           print(response.data["spec"]["items"])

        See Also:

           - :class:`smarter.apps.core.account.serializers.UserSerializer`
           - :meth:`django_orm_to_manifest_dict`
           - :class:`smarter.lib.manifest.response.SmarterJournaledJsonResponse`
           - :class:`smarter.lib.manifest.enum.SamKeys`
           - :class:`smarter.lib.manifest.enum.SAMMetadataKeys`
           - :class:`smarter.lib.manifest.enum.SCLIResponseGet`
           - :class:`smarter.lib.manifest.enum.SCLIResponseGetData`
        """
        command = SmarterJournalCliCommands(self.get.__name__)
        logger.debug("called")
        name: Optional[str] = kwargs.get(SAMMetadataKeys.NAME.value, None)
        items: list[SmarterDictType] = []

        if name:
            user_profiles = UserProfile.objects.filter(account=self.account, user__username=name)
        else:
            user_profiles = UserProfile.objects.filter(account=self.account)
        user_profiles = self.filter_by_annotation_selector(user_profiles, kwargs)
        users = [user_profile.cached_user for user_profile in user_profiles]

        model_titles = self.get_model_titles(serializer=UserSerializer())

        # iterate over the QuerySet and use the manifest controller to create a Pydantic model dump for each Plugin
        for user in users:
            if not isinstance(user, User):
                raise SAMUserBrokerError(
                    message=f"Expected User instance in users QuerySet, got {type(user)}: {user}",
                    thing=self.kind,
                    command=command,
                )
            try:
                self.brokered_user = user
                model_dump = UserSerializer(user).data
                camel_cased_model_dump = self.to_camel_case(model_dump)
                items.append(camel_cased_model_dump)
            except Exception as e:
                raise SAMUserBrokerError(
                    f"Model dump failed for {self.kind} {user.username}", thing=self.kind, command=command
                ) from e
        data = {
            SAMKeys.APIVERSION.value: self.api_version,
            SAMKeys.KIND.value: self.kind,
            SAMKeys.METADATA.value: {"count": len(items)},
            SCLIResponseGet.KWARGS.value: self.params,
            SCLIResponseGet.DATA.value: {
                SCLIResponseGetData.TITLES.value: model_titles,
                SCLIResponseGetData.ITEMS.value: items,
            },
        }
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Apply the manifest data to the Django ORM `User` model and persist changes to the database.

        .. note::

            tags are handled separately because they are of type TaggableManager and
            require a different method to set them.

        :param request: The Django `HttpRequest` object.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.

        :returns: A `SmarterJournaledJsonResponse` containing the updated user manifest.

        .. attention::

           Fields in the manifest that are not editable (e.g., ``id``, ``date_joined``, ``last_login``, ``username``, ``is_superuser``) are removed before saving to the ORM model.

        :raises: :class:`SAMUserBrokerError`
           If the user instance is not set or is invalid

        **Example usage:**

        .. code-block:: python

           response = broker.apply(request)
           print(response.data)

        See Also:

           - :meth:`manifest_to_django_orm`
           - :class:`smarter.apps.core.account.models.User`
           - :class:`SAMUserBrokerError`
        """
        command = SmarterJournalCliCommands(self.apply.__name__)
        logger.debug("called")

        if not isinstance(self.user, User):
            raise SAMUserBrokerError(
                message=f"Authenticated user must be a User instance, got {type(self.user)}: {self.user}",
                thing=self.kind,
                command=command,
            )
        self.constrain_to_superuser(command)

        if not self.manifest:
            raise SAMUserBrokerError("User manifest is not set", thing=self.kind, command=command)

        self.check_authority_over_user(command)
        self.check_authority_over_memberships(command)

        try:
            with transaction.atomic():
                brokered_user = self.brokered_user
                if not brokered_user:
                    brokered_user = User(
                        username=self.manifest.metadata.username,
                        is_superuser=False,
                    )
                    self.brokered_user = brokered_user
                    logger.debug(
                        "Created new (unsaved) User instance for %s",
                        self.kind,
                    )

                self.apply_user_fields(brokered_user)
                brokered_user.save()

                # the accounts that the manifest lists, e.g. an organization's departments, else the account of
                # whoever applies it.
                memberships = self.manifest.spec.accounts
                if memberships is not None:
                    self.apply_memberships(brokered_user, memberships)
                else:
                    self.apply_own_account_profile(brokered_user)
        # pylint: disable=broad-except
        except Exception as e:
            logger.error(
                "Failed to apply manifest to Django ORM for %s: %s",
                self.kind,
                str(e),
                exc_info=True,
            )
            raise SAMUserBrokerError(
                f"Failed to apply {self.kind} {self.brokered_user.email if isinstance(self.brokered_user, User) else None}",
                thing=self.kind,
                command=command,
            ) from e
        self.cache_invalidations()
        return self.json_response_ok(command=command, data=self.command_result())

    def prompt(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        .. attention::

            this is not implemented for the Smarter API User manifest.

        :raises: :class:`SAMBrokerNotImplementedError`
            Always raised to indicate that the prompt operation is not implemented for this manifest type.

        :param request: The Django `HttpRequest` object.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.

        :returns: Never returns; always raises an exception.
        """
        command = SmarterJournalCliCommands(self.prompt.__name__)
        logger.debug("called")
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Describe the Smarter API User manifest by retrieving the corresponding Django ORM `User` model instance.

        :param request: The Django `HttpRequest` object.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments, including the username to describe.

        :returns: A `SmarterJournaledJsonResponse` containing the user manifest data.

        :raises: :class:`SAMBrokerNotFoundError`
           If the user with the specified username does not exist or is not associated with the account.
        :raises: :class:`SAMUserBrokerError`
           If serialization fails for the user.
        """
        command = SmarterJournalCliCommands(self.describe.__name__)
        logger.debug("called")

        if self.manifest is None:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        if not isinstance(self.manifest, SAMUser):
            raise SAMUserBrokerError(
                message=f"Manifest must be of type {SAMUser.__name__} to describe, got {type(self.manifest)}: {self.manifest}",
                thing=self.kind,
                command=command,
            )

        if not self.brokered_user:
            raise SAMBrokerNotFoundError(f"Failed to describe {self.kind}. Not found", thing=self.kind, command=command)

        self.find_described_user(command)

        if self.brokered_user:
            try:
                data = self.manifest.model_dump()
                return self.json_response_ok(command=command, data=data)
            except Exception as e:
                raise SAMUserBrokerError(
                    f"Failed to describe {self.kind} {self.brokered_user.email}", thing=self.kind, command=command
                ) from e
        raise SAMBrokerNotReadyError(f"{self.kind} not ready", thing=self.kind, command=command)

    def find_described_user(self, command: SmarterJournalCliCommands) -> None:
        """
        Find the user that :meth:`describe` describes, and the user's profile in the broker's account.

        :param command: The command, for the errors.
        :raises SAMBrokerNotFoundError: If no user has the username, or the user is not a member of the account.
        """
        try:
            self._user = User.objects.get(username=self.username)
        except User.DoesNotExist as e:
            raise SAMBrokerNotFoundError(
                f"Failed to describe {self.kind} {self.username}. Not found", thing=self.kind, command=command
            ) from e

        try:
            self._user_profile = UserProfile.get_cached_object(user=self._user, account=self.account)
        except UserProfile.DoesNotExist as e:
            raise SAMBrokerNotFoundError(
                f"Failed to describe {self.kind} {self.username}. User is not associated with your account",
                thing=self.kind,
                command=command,
            ) from e

    def delete(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the Smarter API User manifest by removing the corresponding Django ORM `User` model instance.

        :param request: The Django `HttpRequest` object.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments, including the username to delete.

        :returns: A `SmarterJournaledJsonResponse` indicating the result of the delete operation.

        :raises: :class:`SAMBrokerNotFoundError`
           If the user with the specified username does not exist.
        :raises: :class:`SAMUserBrokerError`
           If deletion fails for the user.
        """
        command = SmarterJournalCliCommands(self.delete.__name__)
        logger.debug("called")

        if not isinstance(self.user, User):
            raise SAMUserBrokerError(
                message=f"Authenticated user must be a User instance, got {type(self.user)}: {self.user}",
                thing=self.kind,
                command=command,
            )

        self.constrain_to_superuser(command)

        if not self.brokered_user:
            raise SAMBrokerNotFoundError(f"Failed to delete {self.kind}. Not found", thing=self.kind, command=command)

        if not isinstance(self.params, dict):
            raise SAMBrokerNotImplementedError(message="Params must be a dictionary", thing=self.kind, command=command)
        username = self.params.get("username")
        try:
            user = User.objects.get(username=username)
        except User.DoesNotExist as e:
            raise SAMBrokerNotFoundError(
                f"Failed to delete {self.kind} {username}. Not found", thing=self.kind, command=command
            ) from e

        self._brokered_user = user
        self.verify_no_dependencies(command)
        if user:
            try:
                user.delete()
                return self.json_response_ok(command=command, data={})
            except Exception as e:
                raise SAMUserBrokerError(
                    f"Failed to delete {self.kind} {user.email}", thing=self.kind, command=command
                ) from e
        raise SAMBrokerNotReadyError(f"{self.kind} not ready", thing=self.kind, command=command)

    def deploy(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Deploy the Smarter API User manifest by activating the corresponding Django ORM `User` model instance.

        :param request: The Django `HttpRequest` object.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.

        :raises: :class:`SAMUserBrokerError`
           If deployment fails for the user.

        :returns: A `SmarterJournaledJsonResponse` indicating the result of the deploy operation.
        """
        command = SmarterJournalCliCommands(self.deploy.__name__)
        logger.debug("called")

        if not isinstance(self.user, User):
            raise SAMUserBrokerError(
                message=f"Authenticated user must be a User instance, got {type(self.user)}: {self.user}",
                thing=self.kind,
                command=command,
            )

        self.constrain_to_superuser(command)

        if self.brokered_user:
            try:
                if not self.brokered_user.is_active:
                    self.brokered_user.is_active = True
                    self.brokered_user.save()
                return self.json_response_ok(command=command, data={})
            except Exception as e:
                raise SAMUserBrokerError(
                    f"Failed to deploy {self.kind} {self.brokered_user.email}", thing=self.kind, command=command
                ) from e
        raise SAMBrokerNotReadyError(f"{self.kind} not ready", thing=self.kind, command=command)

    def undeploy(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Undeploy the Smarter API User manifest by deactivating the corresponding Django ORM `User` model instance.

        :param request: The Django `HttpRequest` object.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.

        :raises: :class:`SAMUserBrokerError`
           If undeployment fails for the user.
        """
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        logger.debug("called")

        if not isinstance(self.user, User):
            raise SAMUserBrokerError(
                message=f"Authenticated user must be a User instance, got {type(self.user)}: {self.user}",
                thing=self.kind,
                command=command,
            )

        self.constrain_to_superuser(command)

        if self.brokered_user:
            try:
                if self.brokered_user.is_active:
                    self.brokered_user.is_active = False
                    self.brokered_user.save()
                return self.json_response_ok(command=command, data={})
            except Exception as e:
                raise SAMUserBrokerError(
                    f"Failed to deploy {self.kind} {self.brokered_user.email}", thing=self.kind, command=command
                ) from e
        raise SAMBrokerNotReadyError(f"{self.kind} not ready", thing=self.kind, command=command)

    def logs(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Retrieve logs related to the Smarter API User manifest.

        :param request: The Django `HttpRequest` object.
        :param args: Additional positional arguments.
        :param kwargs: Additional keyword arguments.

        :returns: A `SmarterJournaledJsonResponse` whose logs are empty: a User keeps none.
        """
        logger.debug("called")
        return self.json_response_logs()
