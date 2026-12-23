# pylint: disable=W0718
"""The LLMClient broker's state, and the LLMClient that it brokers."""

from collections.abc import Generator
from contextlib import contextmanager
from typing import List, Optional, Type

from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.const import (
    MANIFEST_KIND,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.model import (
    SAMLLMClient,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config import (
    SAMLLMClientSpecConfig,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.prompt import (
    SAMLLMClientSpecConfigPrompt,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.styles import (
    SAMLLMClientSpecConfigStyles,
)
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
    LLMClientAPIKey,
    LLMClientExtensions,
    LLMClientPlugin,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.broker import (
    AbstractBroker,
)
from smarter.lib.manifest.enum import (
    SAMKeys,
)
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.typing import SmarterDictType

from .common import (
    LLMClientSerializer,
    SAMLLMClientBrokerError,
)

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING, SmarterWaffleSwitches.MANIFEST_LOGGING]
)


class LLMClientBrokerIdentity(AbstractBroker[LLMClient, LLMClient]):
    """
    The first part of :class:`SAMLLMClientBroker`: the broker's state, and the LLMClient that it brokers.

    It holds what the rest of the broker reads: the LLMClient's row, which the broker's user profile owns under
    the manifest's name (:attr:`llmclient`), or one built from the manifest but not yet saved
    (:meth:`new_llmclient`); the names of its plugins and extensions; and its api key. It also answers the
    questions that every broker must: the manifest's kind, the Django model and its serializer, and the
    caches to clear when the LLMClient changes.

    :meth:`raise_for_unknown_keys` rejects a manifest with keys that the LLMClient manifest doesn't define,
    and :meth:`forget_llmclient_on_failure` drops the cached row when applying it fails, so that a failed
    apply leaves no half-built LLMClient behind in the broker.

    The other parts extend this class: :class:`LLMClientBrokerConversion`, :class:`LLMClientBrokerRelations`,
    :class:`LLMClientBrokerDependencies` and :class:`LLMClientBrokerCommands`.
    """

    # override the base abstract manifest model with the LLMClient model
    _manifest: Optional[SAMLLMClient] = None

    _pydantic_model: Type[SAMLLMClient] = SAMLLMClient

    deployable = True

    _llmclient: Optional[LLMClient] = None

    _extensions: Optional[List[str]] = None

    _plugins: Optional[List[str]] = None

    _llmclient_api_key: Optional[LLMClientAPIKey] = None

    _name: Optional[str] = None

    _ready: bool = False

    ORMMetaModelClass = LLMClient
    """The Django ORM model that holds the resource's name and owner: :class:`LLMClient`."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        logger.debug(
            "broker for %s %s is %s.",
            self.kind,
            self.name,
            self.ready_state,
        )

    def raise_for_unknown_keys(self, manifest) -> None:
        """
        Raise a validation error if the manifest has keys that it does not define.

        ``spec.config`` is split into ``prompt`` and ``styles``. A manifest that was written before the
        split has its settings directly in ``spec.config``, and the error says where each belongs now,
        e.g. ``spec.config.appName`` in ``spec.config.prompt.appName``.

        :param manifest: The manifest, as the client sent it.
        :raises SAMValidationError: If the manifest has keys that it does not define.
        """
        spec = manifest.get(SAMKeys.SPEC.value) if isinstance(manifest, dict) else None
        config = spec.get("config") if isinstance(spec, dict) else None
        if isinstance(config, dict):
            moved = []
            for key in config:
                if key in SAMLLMClientSpecConfig.model_fields:
                    continue
                if key in SAMLLMClientSpecConfigPrompt.model_fields:
                    moved.append(f"spec.config.{key} to spec.config.prompt.{key}")
                elif key in SAMLLMClientSpecConfigStyles.model_fields:
                    moved.append(f"spec.config.{key} to spec.config.styles.{key}")
            if moved:
                raise SAMValidationError(
                    f"The {self.kind} manifest's spec.config is split into prompt, which is required, and "
                    f"styles, which is optional. Move {', '.join(moved)}."
                )
        super().raise_for_unknown_keys(manifest)

    @property
    def SerializerClass(self) -> Type[LLMClientSerializer]:
        """
        The Django ORM model serializer class for the LLMClient.

        :returns: The LLMClient Django ORM model serializer class.
        :rtype: Type[ModelSerializer]
        """
        return LLMClientSerializer

    @property
    def llmclient(self) -> Optional[LLMClient]:
        """
        Provides access to the Django ORM model instance representing the current Smarter LLMClient.

        This property reads the LLMClient that the broker's user profile owns under the broker's name,
        and caches it for future access. It never creates one: a new LLMClient is created by
        :py:meth:`apply`, inside its transaction, so that an apply that fails leaves nothing behind.

        :returns: The Django ORM LLMClient instance, or ``None`` if the user profile has no LLMClient
                  of that name.
        :rtype: Optional[LLMClient]

        .. note::

            The returned LLMClient object is essential for linking related resources such as API keys,
            plugins, and extensions, and for performing updates or queries on the llmclient's state.

        .. admonition:: FIX NOTE

            This should be refactored/removed in favor of orm_instance. There is no logic
            in this property that merits it overriding the parent orm_instance property.
        """
        if self._llmclient:
            return self._llmclient

        try:
            # read the database, not the cache: a broker writes this llmclient, so it must be current.
            # get_cached_object(invalidate=True) was current too, but it also emptied the cache that
            # every other reader of this llmclient uses, each time a broker was built.
            self._llmclient = (
                LLMClient.objects.prefetch_related("tags")
                .select_related("user_profile", "user_profile__account", "user_profile__user")
                .get(user_profile=self.user_profile, name=self.name)
            )
        except LLMClient.DoesNotExist:
            logger.debug("%s %s not found for %s", self.kind, self.name, self.user_profile)
            return None

        logger.debug(
            "retrieved existing LLMClient instance %s owned by %s from database.",
            self._llmclient,
            self.user_profile,
        )
        return self._llmclient

    def new_llmclient(self, data: SmarterDictType) -> LLMClient:
        """
        Build, but don't save, the LLMClient that applying the manifest creates.

        :py:meth:`apply` validates and saves it inside its transaction, so that a failed apply
        rolls the new LLMClient back with everything else it wrote.

        :param data: The manifest's fields, from :py:meth:`manifest_to_django_orm`, without the
            read-only fields and the tags.
        :returns: The new, unsaved LLMClient, owned by the broker's user profile.
        :raises SAMLLMClientBrokerError: If the broker has no user profile to own it.
        """
        user_profile = self.user_profile
        if user_profile is None:
            raise SAMLLMClientBrokerError(f"{self.kind} {self.name} has no user profile to own it", thing=self.kind)
        llmclient = LLMClient(**data)
        llmclient.user_profile = user_profile
        logger.debug("building a new %s %s for %s", self.kind, self.name, self.user_profile)
        return llmclient

    @contextmanager
    def forget_llmclient_on_failure(self) -> Generator[None]:
        """
        Drop the broker's cached LLMClient when the block it wraps raises.

        Used inside :py:meth:`apply`'s transaction. The rollback undoes the LLMClient's row, or its
        changed fields, in the database, but not the instance that the broker cached, which would then
        describe an LLMClient that doesn't exist, or values that weren't saved. Without it, the next
        read of :py:attr:`llmclient` reads the database again.

        :raises Exception: Whatever the block raised, unchanged.
        """
        try:
            yield
        except Exception:
            self._llmclient = None
            raise

    @property
    def extensions(self) -> Optional[List[str]]:
        """
        The slugs of the Extensions linked to the LLMClient that this broker manages.

        :returns: The slugs, or ``None`` if there is no LLMClient.
        :rtype: Optional[List[str]]
        """
        if self._extensions:
            return self._extensions
        if not self.llmclient:
            return None
        self._extensions = list(
            LLMClientExtensions.objects.filter(llmclient=self.llmclient)
            .order_by("extension__slug")
            .values_list("extension__slug", flat=True)
        )
        return self._extensions

    @property
    def plugins(self) -> Optional[List[str]]:
        """
        Provides access to the Django ORM model class representing LLMClient plugins.

        This property retrieves a list of the names of the ``LLMClientPlugin`` Django ORM model
        objects that are linked to the LLMClient managed by this broker.
        The plugins extend the functionality of the LLMClient,
        as specified in the manifest.

        If the plugins have already been retrieved and cached, they are returned immediately.
        Otherwise, the property attempts to fetch the plugins from the database using the
        current LLMClient instance. If no plugins are found, ``None`` is returned.

        :returns: A list of names of ``LLMClientPlugin`` instances associated with the LLMClient, or ``None`` if no plugins exist.
        :rtype: Optional[List[str]]
        """
        if self._plugins:
            return self._plugins
        if not self.llmclient:
            return None

        queryset = LLMClientPlugin.objects.filter(llmclient=self.llmclient)
        self._plugins = list(queryset.values_list("plugin_meta__name", flat=True))

        return self._plugins

    @property
    def llmclient_api_key(self) -> Optional[LLMClientAPIKey]:
        """
        Provides access to the API key associated with the current LLMClient instance.

        This property retrieves the ``LLMClientAPIKey`` Django ORM model object that is linked to
        the LLMClient managed by this broker. The API key is used for authenticating requests made
        by the LLMClient and is stored securely in the database.

        If the API key has already been retrieved and cached, it is returned immediately.
        Otherwise, the property attempts to fetch the API key from the database using the
        current LLMClient instance. If no API key is found, ``None`` is returned.

        This property is essential for operations that require authentication or authorization
        on behalf of the LLMClient, such as invoking external APIs or managing secure resources.

        :returns: The ``LLMClientAPIKey`` instance associated with the LLMClient, or ``None`` if no API key exists.
        :rtype: Optional[LLMClientAPIKey]

        .. important::

            If the LLMClientAPIKey is ``None``, it indicates that no API key has been set for the LLMClient,
            which in turn will enable anonymous unauthenticated access for the LLMClient.
        """
        if self._llmclient_api_key:
            return self._llmclient_api_key
        try:
            self._llmclient_api_key = LLMClientAPIKey.objects.get(llmclient=self.llmclient)
        except LLMClientAPIKey.DoesNotExist:
            return None
        return self._llmclient_api_key

    @property
    def formatted_class_name(self) -> str:
        """
        Returns a formatted string representing the class name for logging purposes.

        This property generates a human-readable class name that is used to improve the clarity
        and consistency of log messages throughout the broker. The formatted class name includes
        the parent class name and appends the specific broker class identifier, making it easier
        to trace log entries back to their source within the codebase.

        The formatted class name is especially useful in environments where multiple brokers or
        components are active, as it helps distinguish log messages and aids in debugging and
        monitoring application behavior.

        :returns: A string containing the formatted class name, suitable for use in log output.
        :rtype: str
        """
        class_name = f"{type(self).__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def kind(self) -> str:
        """
        Returns the manifest kind for the Smarter API LLMClient.

        This property provides the specific kind identifier used to classify the Smarter API LLMClient
        manifest within the Smarter platform. The kind is a key component of the manifest schema,
        allowing the system to recognize and process llmclient manifests appropriately. The kind value is defined as a constant in the llmclient manifest model
        and is used throughout the broker to ensure consistency when handling llmclient manifests.

        :returns: The manifest kind string for the Smarter API LLMClient.
        :rtype: str

        .. important::

            The kind property is essential for manifest validation, routing, and processing within
            the Smarter platform.
        """
        return MANIFEST_KIND

    def cache_invalidations(self) -> None:
        """
        Handle broker specific cache invalidation logic.

        We should invalidate
        any cached objects that are related to the LLMClient when any mutation
        occurs. In this case, we need to invalidate the LLMClient cache itself,
        but also any related objects such as the plugins, extensions and
        api keys.

        .. returns: None
        .. rtype: None
        """
        logger.debug("called.", prefix_format=logging.SmarterFormattedText.BOLD_DARK_BLUE)

        # 1.) invalidate the LLMClient cache itself.
        # -----------------------------
        LLMClient.get_cached_object(pk=self.llmclient.id, invalidate=True)  # type: ignore

        # 2.) invalidate anything else in which the llmclient is part of. this could
        # include listviews, the plugins, extensions and api keys.
        # -----------------------------
        LLMClient.get_cached_objects(user_profile=self.user_profile, invalidate=True)

        # 3.) invalidate all children of LLMClient
        # -----------------------------
        llmclient_plugins = LLMClientPlugin.objects.filter(llmclient=self.llmclient)
        for llmclient_plugin in llmclient_plugins:
            LLMClientPlugin.get_cached_object(pk=llmclient_plugin.id, invalidate=True)  # type: ignore

        llmclient_api_keys = LLMClientAPIKey.objects.filter(llmclient=self.llmclient)
        for llmclient_api_key in llmclient_api_keys:
            LLMClientAPIKey.get_cached_object(pk=llmclient_api_key.id, invalidate=True)  # type: ignore

        return super().cache_invalidations()

    @property
    def ORMModelClass(self) -> Type[LLMClient]:
        """
        The Django ORM model class for the LLMClient.

        :returns: The LLMClient Django ORM model class.
        :rtype: Type[LLMClient]
        """
        return LLMClient
