# pylint: disable=W0613
"""
Provides :class:`PluginMeta`, the name, owner and class of a plugin.

It is the row that the rest of Smarter refers to: an LLMClient lists its plugins' PluginMetas, and the plugin's other
rows each point to one.
"""

from typing import Optional

from cache_results import cache_results
from django.conf import settings
from django.db import models
from django.db.models import QuerySet
from smarter_types import SAMPluginClasses

from smarter.apps.core.account.caching import (
    get_cached_admin_user_for_account,
    smarter_cached_objects,
)
from smarter.apps.core.account.models import (
    Account,
    MetaDataWithOwnershipModel,
    MetaDataWithOwnershipModelManager,
    User,
    UserProfile,
)
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.common.exceptions import SmarterValueError
from smarter.common.mixins import SmarterHelperMixin
from smarter.common.utils import mask_email, rfc1034_compliant_str, to_snake_case
from smarter.lib import logging
from smarter.lib.django.shortcuts import reverse
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


class PluginMeta(MetaDataWithOwnershipModel, SmarterHelperMixin):
    """
    A plugin's name, owner and class.

    It is the row that an LLMClient lists, and that the plugin's other rows point to: its :class:`PluginSelector`, its
    :class:`PluginPrompt` and its data. The plugin's class, e.g. ``static``, says which model has the data; see
    :data:`~smarter.apps.backoffice.llmtool.models.PLUGIN_DATA_MAP`. A name is unique among its owner's plugins,
    whatever their classes, and is converted to snake_case when it is saved.

    .. code-block:: python

        plugin_meta = PluginMeta.find_in_account(user_profile, "stackademy_sql")
        plugin_meta.kind
        # SAMKinds.SQL_PLUGIN
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        verbose_name = "Plugin"
        verbose_name_plural = "Plugins"
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="llmtool_pluginmeta_unique"),
        ]

    objects = MetaDataWithOwnershipModelManager["PluginMeta"]()

    PLUGIN_CLASSES = SAMPluginClasses.choices()
    """The classes of plugins supported by Smarter, from smarter-types' :class:`smarter_types.SAMPluginClasses`."""

    plugin_class = models.CharField(
        choices=PLUGIN_CLASSES, help_text="The class name of the plugin", max_length=255, default="PluginMeta"
    )

    def __str__(self) -> str:
        """Return the plugin's owner and name."""
        return str(self.user_profile) + " " + str(self.name) or ""

    def save(self, *args, **kwargs):
        """
        Save the plugin's metadata, with its name in snake_case.

        :param args: Passed on to Django.
        :param kwargs: Passed on to Django.
        :raises SmarterValueError: If the plugin has no name.
        """
        if isinstance(self.name, str) and not SmarterValidator.is_valid_snake_case(self.name):
            snake_case_name = to_snake_case(self.name)
            logger.warning(
                "name %s was not in snake_case. Converted to snake_case: %s",
                self.name,
                snake_case_name,
            )
            self.name = snake_case_name
        self.validate()
        super().save(*args, **kwargs)
        if not isinstance(self.name, str) or not self.name:
            raise SmarterValueError("PluginMeta.save(): name is required after save.")

    @property
    def is_billable_resource(self) -> bool:
        """
        Return whether the resource is billable.

        :returns: True, for every plugin.
        """
        return True

    @property
    def kind(self) -> SAMKinds:
        """
        Return the plugin's SAM kind, which its class decides.

        :returns: The kind, e.g. ``SAMKinds.STATIC_PLUGIN_V2`` for the class ``static``.
        :raises SmarterValueError: If there is no such class of plugin.
        """
        try:
            sam_plugin = SAMKinds.plugin_of_class(self.plugin_class)
        except ValueError as e:
            raise SmarterValueError(f"Unsupported plugin class: {self.plugin_class}") from e
        return sam_plugin.kind

    @property
    def rfc1034_compliant_kind(self) -> Optional[str]:
        """
        Return the plugin's kind in a form that is safe in a url.

        :returns: The kind, in lower case, with hyphens, or None if there is none.
        """
        if self.kind:
            return rfc1034_compliant_str(self.kind.value)
        return None

    @property
    def manifest_url(self) -> str:
        """
        Return the path of the plugin's page in the web console, which shows its manifest.

        The url is reversed against the platform's urlconf, because this property also runs on a deployed LLMClient's
        host, whose urlconf has no plugin pages, e.g. when a prompt's tool call serializes the plugin.

        :returns: The path, which names the plugin by its hashed id.
        """
        # pylint: disable=C0415
        from smarter.apps.backoffice.llmtool.urls import PluginReverseNames

        return reverse(
            f"{PluginReverseNames.namespace}:{PluginReverseNames.detailview}",
            kwargs={"hashed_id": self.hashed_id},
            urlconf=settings.ROOT_URLCONF,
        )

    @property
    def ready(self) -> bool:
        """
        Return whether the plugin's metadata is complete.

        The plugin's other rows are not checked; :class:`~smarter.apps.backoffice.llmtool.plugin.base.PluginBase` checks
        them.

        :returns: True if it is.
        """
        retval = super().ready  # type: ignore[return-value]
        return retval

    # pylint: disable=W0221
    # Unlike its base classes' get_cached_object(), which raise DoesNotExist, this one returns None
    # when there is no such plugin, as its callers expect.
    @classmethod
    def get_cached_object(  # type: ignore[override]
        cls,
        *args,
        invalidate: Optional[bool] = False,
        pk: Optional[int] = None,
        name: Optional[str] = None,
        user: Optional[User] = None,
        user_profile: Optional[UserProfile] = None,
        username: Optional[str] = None,
        account: Optional[Account] = None,
        plugin_class: Optional[str] = None,
        **kwargs,
    ) -> Optional["PluginMeta"]:
        """
        Return a plugin's metadata, by its id, or by its name and owner, from the cache if it is there.

        Unlike the same method of other resources, it returns None, rather than raise ``DoesNotExist``, when there is no
        such plugin.

        :param args: Passed on to the base class.
        :param invalidate: Clear the cached copy, and read it again.
        :param pk: The plugin's id.
        :param name: The plugin's name.
        :param user: The plugin's owner.
        :param user_profile: The plugin's owner, as a user profile.
        :param username: The username of the plugin's owner.
        :param account: The account of the plugin's owner.
        :param plugin_class: The plugin's class, e.g. ``static``, to find only a plugin of that class.
        :param kwargs: Passed on to the base class.
        :returns: The metadata, or None if there is no such plugin.
        """
        # pylint: disable=W0621
        logger.debug(
            "called with pk: %s, name: %s, user id: %s, user_profile: %s, account: %s, plugin_class: %s",
            pk,
            name,
            user.pk if user else None,
            user_profile.id if user_profile else None,  # type: ignore[attr-defined]
            account.id if account else None,  # type: ignore[attr-defined]
            plugin_class,
        )

        @cache_results(cls.cache_expiration)
        def _get_model_by_name_and_userprofile_and_plugin_class(
            name: Optional[str], user_profile_id: int, plugin_class: str
        ) -> Optional["PluginMeta"]:
            """
            Read a plugin's metadata from the database, with its tags and its owner.

            The result is cached.

            :param name: The plugin's name.
            :param user_profile_id: The id of its owner's profile.
            :param plugin_class: The plugin class, e.g. ``static``.
            :returns: The metadata.
            :raises DoesNotExist: If there is no such plugin, which isn't cached.
            """
            try:
                logger.debug(
                    "cache miss for name: %s, user_profile_id: %s, plugin_class: %s",
                    name,
                    user_profile_id,
                    plugin_class,
                )
                retval = (
                    cls.objects.prefetch_related("tags")
                    .select_related("user_profile", "user_profile__account", "user_profile__user")
                    .get(name=name, user_profile_id=user_profile_id, plugin_class=plugin_class)
                )
                logger.debug(
                    "fetched and cached PluginMeta for name: %s, user_profile_id: %s, plugin_class: %s",
                    name,
                    user_profile_id,
                    plugin_class,
                )
                return retval
            except cls.DoesNotExist as e:
                logger.debug(
                    "no PluginMeta found for name: %s, user_profile_id: %s, plugin_class: %s",
                    name,
                    user_profile_id,
                    plugin_class,
                )
                raise cls.DoesNotExist(
                    f"No PluginMeta found for name: {name}, user_profile_id: {user_profile_id}, plugin_class: {plugin_class}"
                ) from e

        if username and not user:
            user_profile = cls._user_profile_for_username(username, account, invalidate)
            user = user_profile.user
            account = account or user_profile.account

        if user_profile is None and user is not None:
            user_profile = cls.user_profile_of(user, account, invalidate)
        cls._check_lookup_keys(pk, user_profile, account, name)

        if invalidate and user_profile and name and plugin_class:
            _get_model_by_name_and_userprofile_and_plugin_class.invalidate(name, user_profile.id, plugin_class)  # type: ignore[union-attr]

        if pk:
            return cls._base_cached_plugin_meta(*args, invalidate=invalidate, pk=pk, **kwargs)

        if not plugin_class:
            return cls._base_cached_plugin_meta(
                *args,
                invalidate=invalidate,
                pk=pk,
                name=name,
                user=user,
                user_profile=user_profile,
                account=account,
                **kwargs,
            )

        if user_profile is None:
            raise SmarterValueError("a UserProfile is required to get a PluginMeta object by plugin_class.")
        return _get_model_by_name_and_userprofile_and_plugin_class(name, user_profile.id, plugin_class)

    @classmethod
    def _user_profile_for_username(
        cls, username: str, account: Optional[Account], invalidate: Optional[bool]
    ) -> UserProfile:
        """
        Return the profile of the user with the given username, for :meth:`get_cached_object`.

        :param username: The user's username.
        :param account: The account, or None for the user's default profile.
        :param invalidate: Whether to refresh the cached profile.
        :returns: The profile.
        :raises SmarterValueError: If the user has no profile there.
        """
        try:
            user_profile = UserProfile.get_cached_object(invalidate=invalidate, username=username, account=account)  # type: ignore[arg-type]
        # the lookup by username raises User.DoesNotExist for an unknown username.
        except (UserProfile.DoesNotExist, User.DoesNotExist):
            logger.debug(
                "No UserProfile found for username: %s, account: %s",
                mask_email(username),
                account.id if account else None,  # type: ignore[attr-defined]
            )
            user_profile = None
        if not user_profile:
            # without a user, the lookup below would find the account's admin.
            raise SmarterValueError(f"No user named {username} was found for account {account}.")
        return user_profile

    @staticmethod
    def _check_lookup_keys(
        pk: Optional[int], user_profile: Optional[UserProfile], account: Optional[Account], name: Optional[str]
    ) -> None:
        """
        Check that :meth:`get_cached_object` has enough to find a plugin by.

        :param pk: The plugin's primary key, if given.
        :param user_profile: The owner's profile, if known.
        :param account: The plugin's account, if given.
        :param name: The plugin's name, if given.
        :returns: None
        :raises SmarterValueError: If there is no pk, no user profile, and no account with a name.
        """
        found_by_account = account is not None and bool(name)
        if not user_profile and not pk and not found_by_account:
            raise SmarterValueError(
                "a pk, a UserProfile and a name, or an account and a name, are required to get a PluginMeta."
            )

    @classmethod
    def _base_cached_plugin_meta(cls, *args, **kwargs) -> Optional["PluginMeta"]:
        """
        Return the PluginMeta that the base class's ``get_cached_object()`` finds, for :meth:`get_cached_object`.

        :param args: Passed on to
            :meth:`get_cached_object
            <smarter.apps.core.account.models.metadata_with_ownership.lookups.OwnedResourceLookups.get_cached_object>`.
        :param kwargs: Passed on to
            :meth:`get_cached_object
            <smarter.apps.core.account.models.metadata_with_ownership.lookups.OwnedResourceLookups.get_cached_object>`.
        :returns: The PluginMeta, or None if the base class returns anything else.
        """
        retval = super().get_cached_object(*args, **kwargs)
        if isinstance(retval, PluginMeta):
            return retval
        return None

    @classmethod
    def user_profile_of(
        cls, user: User, account: Optional[Account], invalidate: Optional[bool]
    ) -> Optional[UserProfile]:
        """
        Return a user's own profile, in the account if one is given, for a lookup of the user's plugins.

        Only a user's own profile: an account alone would resolve to the account's admin, whose plugins are not the
        account's, e.g. those of a department head when the head of IT also administers the department. A plugin's
        name is unique in its account, so :meth:`get_cached_object` finds a plugin by a name and an account,
        whoever owns it.

        :param user: The user.
        :param account: The account, or None for the user's default profile.
        :param invalidate: Whether to refresh the cached profile.
        :returns: The profile, or None if the user has none there.
        """
        try:
            retval = UserProfile.get_cached_object(invalidate=invalidate, user=user, account=account)  # type: ignore[arg-type]
        except (UserProfile.DoesNotExist, User.DoesNotExist):
            logger.debug(
                "No UserProfile found for user id: %s, account: %s",
                user.pk if user else None,
                account.id if account else None,  # type: ignore[attr-defined]
            )
            return None
        return retval

    # pylint: disable=W0222
    @classmethod
    def get_cached_objects(
        cls, invalidate: Optional[bool] = False, user_profile: Optional[UserProfile] = None, taggit=True, **kwargs
    ) -> QuerySet["PluginMeta"]:
        """
        Return a user's own plugins, from the cache if they are there.

        :param invalidate: Clear the cached plugins, and read them again.
        :param user_profile: The plugins' owner.
        :param taggit: Passed on to the base class.
        :param kwargs: Passed on to the base class.
        :returns: The plugins.
        """

        return super().get_cached_objects(invalidate=invalidate, user_profile=user_profile, taggit=taggit, **kwargs)  # type: ignore[return-value]

    @classmethod
    def find_in_account(cls, user_profile: UserProfile, name: str) -> Optional["PluginMeta"]:
        """
        Return the plugin that a user means by its name, among those of their own account.

        It is the user's own plugin, or else one that a colleague shares. Several users of an account may
        each own a plugin of the same name, and a colleague's private one is not found.

        :param user_profile: The user.
        :param name: The plugin's name.
        :returns: The plugin, or None.
        """
        named = cls.objects.filter(name=name, user_profile__account_id=user_profile.account_id)  # type: ignore[attr-defined]
        own = named.filter(user_profile=user_profile).first()
        if own is not None:
            return own
        visible = cls.restrict_readable(named, user_profile.user)
        colleagues: Optional[PluginMeta] = visible.order_by("pk").first()
        return colleagues

    @staticmethod
    def _user_profile_for_id(user_profile_id: Optional[int]) -> Optional[UserProfile]:
        """
        Return the user profile with the given id, for :meth:`get_cached_plugins_for_user_profile_id`.

        :param user_profile_id: The user profile's id.
        :returns: The user profile, or None if there is none.
        """
        try:
            user_profile = UserProfile.get_cached_object(pk=user_profile_id)
        except UserProfile.DoesNotExist:
            logger.debug(
                "No UserProfile found for id: %s",
                user_profile_id,
            )
            user_profile = None
        return user_profile

    @staticmethod
    def _plugins_of_profile(
        profile: Optional[UserProfile],
        invalidate: Optional[bool],
        invalidated_profile_ids: set[Optional[int]],
        error_message: str,
    ) -> QuerySet:
        """
        Return the plugins of a user profile, invalidating each distinct profile's plugins only once.

        The user, the account's admin and Smarter's admin are often the same profile, e.g. when
        the admin applies a manifest: invalidating it three times re-runs the query three times.

        :param profile: The user profile whose plugins to return.
        :param invalidate: Whether to invalidate the cached plugins.
        :param invalidated_profile_ids: The ids of the profiles whose plugins were already invalidated.
            This profile's id is added to it when its plugins are invalidated.
        :param error_message: The message to log, with the profile and the error, if there are no plugins.
        :returns: The profile's plugins, or no plugins if the lookup raises ``PluginMeta.DoesNotExist``.
        """
        try:
            profile_id = getattr(profile, "id", None)
            invalidate_profile = bool(invalidate) and profile_id not in invalidated_profile_ids
            if invalidate_profile:
                invalidated_profile_ids.add(profile_id)
            plugins = PluginMeta.get_cached_objects(user_profile=profile, invalidate=invalidate_profile)
        except PluginMeta.DoesNotExist as e:
            logger.error(
                error_message,
                profile,
                str(e),
            )
            plugins = PluginMeta.objects.none()
        return plugins

    @staticmethod
    def _was_already_added(plugin_meta: "PluginMeta", plugins: list["PluginMeta"]) -> bool:
        """
        Return whether a plugin is already in a list of plugins.

        :param plugin_meta: The plugin.
        :param plugins: The plugins found so far.
        :returns: True if a plugin with the same id is in the list, False otherwise.
        """
        if not plugin_meta:
            logger.error("plugin_meta is None. This is a bug.")
            return False
        for b in plugins:
            if b.id == plugin_meta.id:  # type: ignore[union-attr]
                return True
        return False

    @classmethod
    def get_cached_plugins_for_user_profile_id(
        cls, invalidate: Optional[bool] = False, user_profile_id: Optional[int] = None
    ) -> list["PluginMeta"]:
        """
        Return the plugins that a user can use, from the cache if they are there.

        They are the user's own, those of the account's admin, and those of the platform's admin, without duplicates.

        :param invalidate: Clear the cached plugins, and read them again.
        :param user_profile_id: The id of the user's profile.
        :returns: The plugins.
        """

        try:
            retval: list[PluginMeta] = []
            # invalidate refers to the plugins. The user profile and the account's admin don't change
            # when a plugin does, and their own saves invalidate their caches.
            user_profile = cls._user_profile_for_id(user_profile_id)
            if not user_profile:
                raise SmarterValueError(f"UserProfile with id {user_profile_id} not found.")
            admin_user = get_cached_admin_user_for_account(account=user_profile.cached_account)  # type: ignore[arg-type]
            admin_user_profile = UserProfile.get_cached_object(user=admin_user, account=user_profile.cached_account)  # type: ignore[arg-type]
            # the ids of the profiles whose plugins were already invalidated: the user, the account's
            # admin and Smarter's admin are often the same profile.
            invalidated_profile_ids: set[Optional[int]] = set()

            def get_plugins_for_account() -> QuerySet:
                """
                Return the plugins of the user, of the account's admin and of the platform's admin, in one queryset.

                :returns: The plugins that the user may read, by name.
                """
                user_plugins = cls._plugins_of_profile(
                    user_profile,
                    invalidate,
                    invalidated_profile_ids,
                    "Error retrieving user plugins for %s: %s",
                )
                admin_plugins = cls._plugins_of_profile(
                    admin_user_profile,
                    invalidate,
                    invalidated_profile_ids,
                    "Error retrieving admin plugins for %s: %s",
                )
                smarter_plugins = cls._plugins_of_profile(
                    smarter_cached_objects.smarter_admin_user_profile,
                    invalidate,
                    invalidated_profile_ids,
                    "Error retrieving smarter plugins for %s: %s",
                )

                @cache_results(15)
                def _combined_plugins_list(use_profile_id: int, class_name: str = PluginMeta.__name__) -> QuerySet:
                    """
                    Combine the three querysets, without duplicates or other people's private plugins.

                    The result is cached for 15 seconds.

                    :param use_profile_id: The id of the user's profile, which is the cache key.
                    :param class_name: The class's name, which is part of the cache key.
                    :returns: The plugins, by name.
                    """

                    combined_plugins = user_plugins | admin_plugins | smarter_plugins
                    # the account admin's private plugins are theirs alone.
                    combined_plugins = PluginMeta.restrict_readable(combined_plugins, user_profile.user)  # type: ignore[arg-type]
                    combined_plugins = (
                        combined_plugins.distinct()
                        .select_related("user_profile", "user_profile__account", "user_profile__user")
                        .order_by("name")
                    )
                    logger.debug(
                        "fetched and cached combined plugins list for user_profile_id=%s: %d plugins",
                        use_profile_id,
                        len(combined_plugins),
                    )
                    return combined_plugins

                if invalidate:
                    _combined_plugins_list.invalidate(user_profile.id, class_name=PluginMeta.__name__)  # type: ignore[attr-defined]
                return _combined_plugins_list(user_profile.id, class_name=PluginMeta.__name__)  # type: ignore[return-value]

            plugins = get_plugins_for_account()

            for plugin_meta in plugins:
                if not cls._was_already_added(plugin_meta, retval):
                    retval.append(plugin_meta)

            return retval

        # pylint: disable=broad-except
        except Exception:
            # the user profile's id, because the lookup of the user profile itself may be what failed.
            logger.error(
                "Exception occurred while getting plugins for user_profile_id %s.",
                user_profile_id,
            )
            return []
