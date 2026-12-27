# pylint: disable=W0613
"""PluginMeta model for defining the selection strategy and search terms for Smarter plugins."""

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
from smarter.common.utils import rfc1034_compliant_str, to_snake_case
from smarter.lib import logging
from smarter.lib.django.shortcuts import reverse
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


class PluginMeta(MetaDataWithOwnershipModel, SmarterHelperMixin):
    """
    Represents the core metadata for a Smarter plugin, serving as the central registry for all plugin types.

    This class defines the essential identifying and descriptive information for a plugin, including its name,
    description, type (static, SQL, or API), version, user_profile, and associated tags. Each plugin is uniquely
    associated with an account and a user_profile, ensuring that plugin names are unique per account and
    enforcing a snake_case naming convention for consistency and compatibility.

    The ``PluginMeta`` model acts as the anchor point for related plugin configuration and data models, such as
    :class:`PluginDataStatic`, :class:`PluginDataSql`, and :class:`PluginDataApi`, which store the specific
    data and behavior for each plugin type. It is also linked to selection and prompt configuration through
    :class:`PluginSelector` and :class:`PluginPrompt`, enabling flexible plugin discovery and LLM prompt customization.

    Validation logic within this class ensures that plugin names conform to required standards, and class methods
    provide efficient, cached access to plugin instances for a given user or account.

    This model is foundational for the Smarter plugin system, enabling the organization, discovery, and management
    of all plugins within an account, and supporting integration with the broader plugin data and connection models
    defined in this module.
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
        return str(self.user_profile) + " " + str(self.name) or ""

    def save(self, *args, **kwargs):
        """
        Override the save method to validate the field dicts.

        This method ensures that all relevant fields are validated before saving the model instance.
        For example, it checks that the name is in snake_case and converts it if necessary, logs a warning if conversion occurs,
        and calls the model's ``validate()`` method to enforce any additional validation logic defined on the model.
        After validation, it proceeds with the standard Django save operation.

        :param args: Positional arguments passed to the parent save method.
        :param kwargs: Keyword arguments passed to the parent save method.

        :return: None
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
        Indicates whether the model instance is considered a billable resource.

        This property can be overridden in subclasses to specify which models are billable.
        By default, it returns False, indicating that the base TimestampedModel is not billable.

        :returns: True if the instance is billable, False otherwise.
        :rtype: bool
        """
        return True

    @property
    def kind(self) -> SAMKinds:
        """
        Return the kind of the plugin based on its class.

        This property is used to determine how the plugin should be handled by the system.
        It maps the plugin's class to a corresponding :class:`~smarter_types.kinds.SAMKinds` enumeration value.

        :return: The kind of the plugin as a :class:`~smarter_types.kinds.SAMKinds` enum.
        :rtype: SAMKinds

        **Example:**

        .. code-block:: python

            plugin.plugin_class = 'static'
            plugin.kind  # SAMKinds.STATIC_PLUGIN
        """
        try:
            sam_plugin = SAMKinds.plugin_of_class(self.plugin_class)
        except ValueError as e:
            raise SmarterValueError(f"Unsupported plugin class: {self.plugin_class}") from e
        return sam_plugin.kind

    @property
    def rfc1034_compliant_kind(self) -> Optional[str]:
        """
        Returns a URL-friendly kind for the llmclient.

        This is a convenience property that returns an RFC 1034-compliant kind for the llmclient,
        suitable for use in URLs and DNS labels.

        **Example:**

        .. code-block:: python

            self.kind  # 'Static'
            self.rfc1034_compliant_kind  # 'static'

        :return: The RFC 1034-compliant kind, or None if ``self.kind`` is not set.
        :rtype: Optional[str]
        """
        if self.kind:
            return rfc1034_compliant_str(self.kind.value)
        return None

    @property
    def manifest_url(self) -> str:
        """
        Returns the URL to the plugin's manifest.

        This property constructs the URL to the plugin's manifest based on its kind and RFC 1034-compliant name.
        The URL follows the pattern: ``/plugins/{kind}/{name}/manifest/``, where ``{kind}`` is the RFC 1034-compliant kind
        of the plugin, and ``{name}`` is the RFC 1034-compliant name of the plugin.

        **Example:**

        .. code-block:: python

            self.rfc1034_compliant_kind  # 'static'
            self.rfc1034_compliant_name  # 'example-plugin
            self.manifest_url  # '/plugins/static/example-plugin/manifest/'

        The url is reversed against the platform's urlconf, because this property
        also runs on a deployed LLMClient's host, whose urlconf has no plugin pages,
        e.g. when a prompt's tool call serializes the plugin.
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
        Returns True if the plugin is ready to be used.

        This property checks if the plugin has all the necessary data and configuration to be considered ready for use.
        The specific criteria for readiness may depend on the plugin class and other factors, and can be implemented as needed.

        :return: True if the plugin is ready, False otherwise.
        :rtype: bool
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
        Return a single instance of PluginMeta by primary key or by name and user.

        This method caches the results to improve performance.

        :param name: The name of the plugin to retrieve.
        :type name: str
        :param user: The user who owns the plugin.
        :type user: User
        :param account: The account associated with the plugin.
        :type account: Account
        :param username: The username of the user who owns the plugin.
        :type username: str
        :param invalidate: If True, invalidate the cache for this query.
        :type invalidate: bool
        :return: A PluginMeta instance if found, otherwise None.
        :rtype: Optional[PluginMeta]
        """
        # pylint: disable=W0621
        logger.debug(
            "called with pk: %s, name: %s, user: %s, user_profile: %s, account: %s, plugin_class: %s",
            pk,
            name,
            user.username if user else None,
            user_profile.id if user_profile else None,  # type: ignore[attr-defined]
            account.id if account else None,  # type: ignore[attr-defined]
            plugin_class,
        )

        @cache_results(cls.cache_expiration)
        def _get_model_by_name_and_userprofile_and_plugin_class(
            name: Optional[str], user_profile_id: int, plugin_class: str
        ) -> Optional["PluginMeta"]:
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
                username,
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
                "No UserProfile found for user: %s, account: %s",
                user.username,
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
        Return a QuerySet of all PluginMeta instances for the given user profile.

        This method caches the results to improve performance.

        :param invalidate: If True, invalidate the cache for this query.
        :type invalidate: bool
        :param user_profile: The user profile whose plugins should be retrieved.
        :type user_profile: UserProfile
        :param taggit: Passed on to
            :meth:`get_cached_objects
            <smarter.apps.core.account.models.metadata_with_ownership.lookups.OwnedResourceLookups.get_cached_objects>`.
        :param kwargs: Passed on to
            :meth:`get_cached_objects
            <smarter.apps.core.account.models.metadata_with_ownership.lookups.OwnedResourceLookups.get_cached_objects>`.
        :return: A QuerySet of PluginMeta instances for the user profile.
        :rtype: QuerySet[PluginMeta]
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
        Return a list of all instances of PluginMeta for the given user.

        This method caches the results to improve performance.

        :param user_profile_id: The ID of the user profile whose plugins should be retrieved.
        :type user_profile_id: int
        :param invalidate: Whether to invalidate the cache before retrieving the plugins.
        :type invalidate: bool
        :return: A list of PluginMeta instances for the user profile.
        :rtype: list[PluginMeta]

        See also:

        - :func:`cache_results.decorators.cache_results`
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
                    Short-lived cache for combined plugins list.

                    Combines user, admin, and smarter plugins into a single queryset
                    and caches the result for 15 seconds to improve performance.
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
