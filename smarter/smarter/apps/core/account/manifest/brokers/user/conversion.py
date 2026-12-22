# pylint: disable=W0718
"""The User broker's conversion between a User manifest and the Django ORM."""

from typing import Optional

from django.core import serializers

from smarter.apps.core.account.manifest.brokers.user.common import (
    LOGGED_FIELDS,
    SAMUserBrokerError,
    logger,
)
from smarter.apps.core.account.manifest.brokers.user.identity import UserBrokerIdentity
from smarter.apps.core.account.manifest.models.user.metadata import SAMUserMetadata
from smarter.apps.core.account.manifest.models.user.model import SAMUser
from smarter.apps.core.account.manifest.models.user.spec import (
    SAMUserAccountMembership,
    SAMUserSpec,
    SAMUserSpecConfig,
)
from smarter.apps.core.account.manifest.models.user.status import SAMUserStatus
from smarter.apps.core.account.models import (
    User,
    UserProfile,
)
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.common.utils.decorators import camel_case
from smarter.lib import json, logging
from smarter.lib.typing import SmarterDictType, required


class UserBrokerConversion(UserBrokerIdentity):
    """Converting between a User manifest and the Django ORM."""

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the Smarter API User manifest (Pydantic model) into a dictionary suitable for Django ORM operations.

        :returns: A dictionary with keys and values formatted for Django ORM model assignment.

        .. note::

           Field names are automatically converted from camelCase to snake_case to match Django conventions.

        .. attention::

           The returned dictionary may include fields that are not editable in the Django ORM model. Ensure you filter out read-only fields before saving.

        **Example usage:**

        .. code-block:: python

           orm_data = broker.manifest_to_django_orm()
           for key, value in orm_data.items():
               setattr(user, key, value)
           user.save()

        See Also:

           - :meth:`django_orm_to_manifest_dict`
           - :class:`smarter.apps.core.account.models.User`
        """
        if not isinstance(self.manifest, SAMUser):
            raise SAMUserBrokerError(
                message=f"Manifest must be of type {SAMUser.__name__} to convert to Django ORM, got {type(self.manifest)}: {self.manifest}",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        metadata = super().manifest_to_django_orm()
        config_dump = self.manifest.spec.config.model_dump()
        config_dump = self.to_snake_case(config_dump)
        if not isinstance(config_dump, dict):
            config_dump = json.loads(json.dumps(config_dump))
        retval = {**metadata, **config_dump}
        logger.debug(
            "Converted manifest to Django ORM dictionary for %s: %s",
            self.kind,
            retval,
        )
        return retval

    @camel_case()
    def django_orm_to_manifest_dict(self) -> Optional[SmarterDictType]:
        """
        Convert a Django ORM `User` model instance into a dictionary formatted for Pydantic manifest consumption.

        :returns: A dictionary representing the Smarter API User manifest, or `None` if the user is not set.

        .. note::

           Field names are automatically converted from snake_case to camelCase for compatibility with Pydantic models.

        :raises: :class:`SAMUserBrokerError` if `self.brokered_user` is not set.

        **Example usage:**

        .. code-block:: python

           manifest_dict = broker.django_orm_to_manifest_dict()
           if manifest_dict:
               print(manifest_dict["spec"]["config"]["email"])

        See Also:

           - :meth:`manifest_to_django_orm`
           - :class:`SAMUser`
           - :class:`smarter.apps.core.account.models.User`
           - :class:`smarter.lib.manifest.enum.SamKeys`
           - :class:`smarter.lib.manifest.enumSAMMetadataKeys`
           - :class:`smarter.lib.manifest.enumSAMUserSpecKeys`
        """
        if not self.manifest:
            raise SAMUserBrokerError("User manifest is not set", thing=self.kind)

        retval = self.manifest.model_dump()
        logger.debug(
            "Converted Django ORM User instance to manifest dictionary for %s: %s",
            self.kind,
            retval,
        )
        return retval

    @property
    def manifest(self) -> Optional[SAMUser]:
        """
        Get the manifest for the Smarter API User as a Pydantic model.

        :returns: A `SAMUser` Pydantic model instance representing the Smarter API User manifest, or None if not initialized.

        .. note::

           The top-level manifest model (`SAMUser`) must be explicitly initialized with manifest data, typically using ``**data`` from the client's manifest data.

        .. warning::

           If the manifest data or its metadata is missing, the manifest will not be initialized and None may be returned.

        **Example usage**::

            # Access the manifest property
            manifest = broker.manifest
            if manifest:
                print(manifest.apiVersion, manifest.kind)
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMUser):
                raise SAMUserBrokerError(
                    message=f"Invalid manifest type for {self.kind} broker: {type(self._manifest)}",
                    thing=self.kind,
                    command=SmarterJournalCliCommands.APPLY,
                )
            return self._manifest
        # an unauthenticated request, e.g. for the example manifest, has no account, but may have a brokered user.
        if not self.account and not self.brokered_user:
            logger.warning("called with no account")
            return None
        # 1.) prioritize the client's manifest data if available. if it was provided
        #     in the request body then this is the authoritative source.
        if self.manifest_data is not None:
            self._manifest = SAMUser.model_validate(self.manifest_sections)
        # 2.) next, (and only if there is no manifest data) try to initialize
        #     from existing Account model if available
        elif self.brokered_user:
            if not isinstance(self.brokered_user_profile, UserProfile):
                raise SAMUserBrokerError(
                    message="Brokered user profile is not properly initialized. Cannot initialize manifest.",
                    thing=self.kind,
                    command=SmarterJournalCliCommands.APPLY,
                )
            self._manifest = SAMUser(
                apiVersion=self.api_version,
                kind=self.kind,
                metadata=SAMUserMetadata(
                    name=self.brokered_user.username,
                    description=self.brokered_user_profile.description or "no description",
                    version=self.brokered_user_profile.version,
                    username=self.brokered_user_profile.user.username,
                    tags=self.brokered_user_profile.tags_list,
                    annotations=self.brokered_user_profile.annotations,
                ),
                spec=SAMUserSpec(
                    config=SAMUserSpecConfig(
                        firstName=self.brokered_user.first_name,
                        lastName=self.brokered_user.last_name,
                        email=self.brokered_user.email,
                        isStaff=self.brokered_user.is_staff,
                        isActive=self.brokered_user.is_active,
                        # a password is never described, nor which Secret set it.
                        passwordSecret=None,
                    ),
                    accounts=self.memberships_for_manifest(),
                ),
                status=SAMUserStatus(
                    # the brokered user's account, which is not necessarily the requester's.
                    account_number=required(
                        self.brokered_user_profile.account.account_number, "user_profile.account.account_number"
                    ),
                    recordLocator=f"user-{self.brokered_user.id}-###-###-###",  # type: ignore
                    username=self.brokered_user.username,
                    created=self.brokered_user.date_joined,
                    modified=self.brokered_user.last_login or self.brokered_user.date_joined,
                ),
            )
            return self._manifest
        if not self._manifest:
            logger.debug("could not be initialized")
        return self._manifest

    @property
    def orm_instance(self) -> Optional[User]:
        """
        Return the Django ORM model instance for the broker.

        :return: The Django ORM model instance for the broker.
        :rtype: Optional[TimestampedModel]
        """
        if self._orm_instance:
            return self._orm_instance

        # DEBUG: commands such as example-manifest and json-schema need no name. The
        # commands that do need one fail with their own error.
        if not self.name:
            logger.debug(
                "no name, so there is no %s instance to retrieve",
                User.__name__,
            )
            return None

        try:
            logger.debug(
                "attempting to retrieve %s instance for user=%s, name=%s",
                User.__name__,
                self.user,
                self.name,
            )
            self._orm_instance = User.objects.get(username=self.name)
            logger.debug(
                "retrieved %s instance: %s",
                User.__name__,
                serializers.serialize("json", [self._orm_instance], fields=LOGGED_FIELDS),
            )
            return self._orm_instance
        except User.DoesNotExist:
            # DEBUG: the caller decides whether a missing User is an error, e.g. describe
            # answers 404.
            logger.debug(
                "%s instance does not exist for account=%s, name=%s",
                User.__name__,
                self.account,
                self.name,
            )
            return None

    def orm_meta_instance_setter(self) -> None:
        """Override the base method to initialize the ORM meta model instance for the broker."""
        if self._orm_instance:
            logger.debug(
                "ORM instance is already set. Setting ORM meta instance to ORM instance.",
            )
            self._orm_meta_instance = self._orm_instance  # type: ignore
            return
        if not self.name:
            logger.debug(
                "name is not set. Cannot retrieve ORM meta instance for %s.",
                User.__name__,
            )
            return

        self._orm_meta_instance = None
        try:
            self._orm_meta_instance = User.objects.get(username=self.name)  # type: ignore
            logger.debug(
                "initialized %s meta: %s",
                User.__name__,
                serializers.serialize("json", [self.orm_meta_instance], fields=LOGGED_FIELDS),  # type: ignore
            )
        except User.DoesNotExist:
            logger.warning(
                "%s meta instance does not exist for %s owned by %s",
                User.__name__,
                self.name,
                self.account,
            )
        except Exception as e:
            logger.error(
                "unexpected error retrieving %s meta instance for %s owned by %s: %s",
                User.__name__,
                self.name,
                self.account,
                str(e),
            )

    def cache_invalidations(self) -> None:
        """
        Invalidate any relevant caches for the brokered user.

        Invalidates the cached UserProfile of the brokered user in each account they belong to, which with
        ``spec.accounts`` need not include the current account.
        """
        logger.debug("called.", prefix_format=logging.SmarterFormattedText.BOLD_DARK_BLUE)
        accounts = [self.account]
        if isinstance(self.brokered_user, User) and self.brokered_user.pk:
            for profile in UserProfile.objects.filter(user=self.brokered_user).select_related("account"):
                accounts.append(profile.account)
        for account in accounts:
            try:
                UserProfile.get_cached_object(invalidate=True, user=self.brokered_user, account=account)  # type: ignore
            except UserProfile.DoesNotExist:
                pass
        return super().cache_invalidations()

    def memberships_for_manifest(self) -> Optional[list[SAMUserAccountMembership]]:
        """
        The brokered user's memberships, for ``describe``: every one, but only for a superuser.

        Anyone else sees the user as a member of the current account only, without ``spec.accounts``, so that a
        user's other accounts aren't shown to the administrators of one of them.

        :returns: The memberships, or None.
        """
        if not isinstance(self.user, User) or not self.user.is_superuser:
            return None
        if not isinstance(self.brokered_user, User):
            return None
        profiles = UserProfile.objects.filter(user=self.brokered_user).select_related("account").order_by("pk")
        retval = []
        for profile in profiles:
            membership = SAMUserAccountMembership(
                accountNumber=str(profile.account.account_number), isAccountAdmin=profile.is_account_admin
            )
            retval.append(membership)
        return retval
