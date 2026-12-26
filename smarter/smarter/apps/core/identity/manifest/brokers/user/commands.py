# pylint: disable=W0718
"""
The commands of the kind ``User``: what ``smarter apply``, ``get``, ``describe`` and ``delete`` do with a user.

An administrator uses them when people join and leave: to create a user, to see who is in the account, to lock someone
out, and finally to delete a user who owns nothing any more. Each command is a method of :class:`UserBrokerCommands`. It
receives the HTTP request that the command line sent, and returns a response, which is recorded in the Smarter Journal.

**Who may do what**

- ``apply``, ``delete``, ``deploy`` and ``undeploy`` are for superusers only. They change the person's user, which every
  account to which the person belongs has in common.
- ``get`` and ``describe`` are limited to the users of the account of whoever sends the command.

**Deploying a user**

``undeploy`` deactivates a user, who then can't sign in, and ``deploy`` activates them again. Nothing is deleted, so it
is the right command for someone who is only absent, or while it is decided what to do with their resources.

A command that fails raises a :class:`~smarter.lib.manifest.broker.SAMBrokerError`, which the API converts into an error
response.
"""

import datetime
from typing import TYPE_CHECKING, Optional

from django.db import transaction

from smarter.apps.core.account.models import (
    User,
    UserProfile,
)
from smarter.apps.core.account.serializers import UserSerializer
from smarter.apps.core.identity.manifest.models.user.metadata import SAMUserMetadata
from smarter.apps.core.identity.manifest.models.user.model import SAMUser
from smarter.apps.core.identity.manifest.models.user.spec import (
    SAMUserSpec,
    SAMUserSpecConfig,
)
from smarter.apps.core.identity.manifest.models.user.status import SAMUserStatus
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

from .common import (
    SAMUserBrokerError,
    logger,
)
from .dependencies import (
    UserBrokerDependencies,
)

if TYPE_CHECKING:
    from django.http import HttpRequest


class UserBrokerCommands(UserBrokerDependencies):
    """
    The part of the User broker that implements the commands of the ``smarter`` command line.

    It extends :class:`~smarter.apps.core.identity.manifest.brokers.user.dependencies.UserBrokerDependencies`, and with
    it every other part, whose methods it combines.
    :class:`~smarter.apps.core.identity.manifest.brokers.user.SAMUserBroker`, the class that is registered for the kind,
    adds nothing to it.

    Start with :meth:`apply`, which creates or updates a user, and :meth:`describe`, which returns one as a manifest.
    :meth:`delete` identifies the user differently from the other commands: by the ``username`` query parameter.
    """

    def example_manifest(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example of a User manifest, whose values are all fictitious.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :returns: The journaled response, whose data is the example manifest.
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
        Return the users of the requester's account.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: The command's parameters. ``name`` limits the result to one username, and an annotation selector
            to the users whose profiles match.
        :returns: The journaled response, with the titles of the columns and one item for each user.
        :raises SAMUserBrokerError: If a user cannot be serialized.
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
        Create the user that the manifest describes, or update them if they exist.

        The user and their memberships are saved in one transaction. A new user is never a superuser. The memberships
        are those in ``spec.accounts``, or else one in the account of whoever applies the manifest. Finally, the user's
        cached profiles are discarded.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :returns: The journaled response, whose data identifies the user by API version, kind and name.
        :raises SAMBrokerPermissionError: If the applier is not a superuser.
        :raises SAMUserBrokerError: If the request has no authenticated user or no manifest, or the user cannot be
            saved.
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
        Raise an exception, because a user cannot be prompted.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :raises SAMBrokerNotImplementedError: Always.
        """
        command = SmarterJournalCliCommands(self.prompt.__name__)
        logger.debug("called")
        raise SAMBrokerNotImplementedError(message="Prompt not implemented", thing=self.kind, command=command)

    def describe(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the manifest of an existing user of the requester's account.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :returns: The journaled response, whose data is the user's manifest, including the status.
        :raises SAMBrokerNotFoundError: If the user does not exist, or does not belong to the account.
        :raises SAMUserBrokerError: If the manifest cannot be built.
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
        Check that the user that :meth:`describe` describes exists, and belongs to the requester's account.

        As a side effect, the broker's ``user`` and ``user_profile`` become those of the described user, in place of the
        requester's.

        :param command: The command that is being processed, which the error reports.
        :raises SAMBrokerNotFoundError: If no user has the username, or the user does not belong to the account.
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
        Delete the user whose username is in the request's ``username`` query parameter.

        The user must own no resources, because deleting a user would delete these too.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :returns: The journaled response, whose data is empty.
        :raises SAMBrokerPermissionError: If the requester is not a superuser.
        :raises SAMBrokerNotFoundError: If the broker's user does not exist, or no user has the ``username``.
        :raises SAMBrokerDependenciesError: If the user still owns resources.
        :raises SAMUserBrokerError: If the request has no authenticated user, or the user cannot be deleted.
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
        Activate the user, so that they can sign in.

        An active user is left unchanged.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :returns: The journaled response, whose data is empty.
        :raises SAMBrokerPermissionError: If the requester is not a superuser.
        :raises SAMBrokerNotReadyError: If the user does not exist.
        :raises SAMUserBrokerError: If the request has no authenticated user, or the user cannot be saved.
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
        Deactivate the user, so that they can no longer sign in.

        An inactive user is left unchanged.

        Nothing is deleted: the user keeps their memberships and resources, and :meth:`deploy` activates them again.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :returns: The journaled response, whose data is empty.
        :raises SAMBrokerPermissionError: If the requester is not a superuser.
        :raises SAMBrokerNotReadyError: If the user does not exist.
        :raises SAMUserBrokerError: If the request has no authenticated user, or the user cannot be saved.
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
        Return empty logs, because a user has none.

        :param request: The request.
        :param args: Additional positional arguments, which are ignored.
        :param kwargs: Additional keyword arguments, which are ignored.
        :returns: The journaled response, whose logs are an empty string.
        """
        logger.debug("called")
        return self.json_response_logs()
