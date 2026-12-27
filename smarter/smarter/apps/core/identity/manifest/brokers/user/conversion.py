# pylint: disable=W0718
"""
Conversion between a User manifest and the ``User`` and ``UserProfile`` models, in both directions.

To the person who writes a manifest, a user is one thing: a name, an email address, a description, a list of accounts.
The database keeps it in several rows. The ``User`` has what is true of the person everywhere, and a ``UserProfile`` for
each account has the description, version, tags and annotations that belong to the membership. The broker converts one
form into the other.

- **From the manifest to the models**, for ``smarter apply``: :meth:`~UserBrokerConversion.manifest_to_django_orm`
  returns the values to save, by their snake_case names. For example, ``firstName: Ada`` becomes ``{"first_name":
  "Ada"}``.
- **From the models to the manifest**, for ``smarter describe``: :attr:`~UserBrokerConversion.manifest` builds the
  manifest of an existing user.

**What a manifest never reveals**

- The password, or the name of the Secret from which it was set.
- The other accounts to which the person belongs, unless a superuser asks. Otherwise, the administrator of one client of
  a consultancy could see who the other clients are. See :meth:`~UserBrokerConversion.memberships_for_manifest`.
"""

from typing import Optional

from django.core import serializers

from smarter.apps.core.account.models import (
    User,
    UserProfile,
)
from smarter.apps.core.identity.manifest.models.user.metadata import SAMUserMetadata
from smarter.apps.core.identity.manifest.models.user.model import SAMUser
from smarter.apps.core.identity.manifest.models.user.spec import (
    SAMUserAccountMembership,
    SAMUserSpec,
    SAMUserSpecConfig,
)
from smarter.apps.core.identity.manifest.models.user.status import SAMUserStatus
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.common.utils.decorators import camel_case
from smarter.lib import json, logging
from smarter.lib.typing import SmarterDictType, required

from .common import (
    LOGGED_FIELDS,
    SAMUserBrokerError,
    logger,
)
from .identity import UserBrokerIdentity


class UserBrokerConversion(UserBrokerIdentity):
    """
    The part of the User broker that converts between a User manifest and the Django models.

    It extends :class:`~smarter.apps.core.identity.manifest.brokers.user.identity.UserBrokerIdentity`, which finds the
    user. Start with :attr:`manifest`, which the commands use whether the request contained a manifest or only a name.

    :meth:`manifest_to_django_orm` and :meth:`django_orm_to_manifest_dict` are the two directions of the conversion.
    :meth:`cache_invalidations` must run after every change, because a user's profiles are cached.
    """

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest's ``metadata`` and ``spec.config`` into values for the Django models.

        The result also contains values that must not be written to a ``User``, such as ``username``, ``tags`` and the
        name of the ``password_secret``. ``apply_user_fields()`` removes them.

        :returns: The values, by their snake_case names.
        :raises SAMUserBrokerError: If the manifest is missing or of another kind.
        :raises SAMBrokerNotReadyError: If the broker has no user profile.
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
        Return the user's manifest as a dictionary with camelCase keys.

        :returns: The manifest's sections, by key.
        :raises SAMUserBrokerError: If the broker has no manifest.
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
        The User manifest, or None if there is neither manifest data nor an existing user.

        It is built once, and then kept:

        1. If the request contains a manifest, it is validated and returned.
        2. Otherwise, the manifest is built from :attr:`brokered_user` and their profile. ``passwordSecret`` is always
           null, and ``status`` describes the user's own account, which is not necessarily that of the user who made the
           request.

        It is also None if the request has no account and the broker has no user, as for an unauthenticated request for
        the example manifest.

        :raises SAMUserBrokerError: If the user has no profile that the requester may see, or the stored manifest is not
            a ``SAMUser``.
        :raises pydantic.ValidationError: If the request's manifest is not valid.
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
        The user's database row, or None if the broker has no name or no user has it.

        It is looked up by username, and then kept. A missing user is logged at DEBUG, because the caller decides
        whether that is an error.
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
            self._orm_instance = User.objects.get(username=self.lookup_username)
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
        """
        Set the broker's metadata instance, which for this kind is the ``User`` itself.

        It overrides the base method, which looks for a resource by its owner, because a user has none. The user that
        :attr:`orm_instance` already found is reused, and otherwise they are looked up by username. If they do not
        exist, or the lookup fails, the reason is logged, and the metadata instance remains unset.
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
                User.__name__,
            )
            return

        self._orm_meta_instance = None
        try:
            self._orm_meta_instance = User.objects.get(username=self.lookup_username)  # type: ignore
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
        Discard the user's cached profiles, after the user has changed.

        Every account to which the user belongs is included, because ``spec.accounts`` need not list the account of
        whoever applied the manifest. The base method then sends the signal that invalidates the caches of other apps.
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
        Return the user's memberships for the manifest's ``spec.accounts``, if the requester is a superuser.

        For anyone else, the manifest omits ``spec.accounts``, so that the administrators of one account cannot see to
        which others a user belongs.

        :returns: Every membership, oldest first, or None if the requester is not a superuser or the user does not
            exist.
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
