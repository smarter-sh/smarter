# pylint: disable=W0718
"""The first part of the LLMClient broker: its state, and the LLMClient that it manages."""

from collections.abc import Generator
from contextlib import contextmanager
from typing import List, Optional, Type

from smarter.apps.core.manifest.broker import AbstractBroker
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
    The state of :class:`SAMLLMClientBroker`, and the LLMClient that it manages.

    - :attr:`llmclient` is the row that the broker's user profile owns under the manifest's name, and
      :meth:`new_llmclient` builds one, unsaved, for a manifest that is applied for the first time.
    - :attr:`plugins`, :attr:`extensions` and :attr:`llmclient_api_key` read what is linked to it.
    - :meth:`raise_for_unknown_keys` rejects a manifest that has keys that the LLMClient manifest doesn't define.
    - :meth:`forget_llmclient_on_failure` discards the cached row when ``apply`` fails.
    - :meth:`cache_invalidations` invalidates the caches that a change to the LLMClient makes stale.

    :class:`LLMClientBrokerConversion` extends this class, and the other parts of the broker extend that one in turn.
    """

    # override the base abstract manifest model with the LLMClient model
    _manifest: Optional[SAMLLMClient] = None

    _pydantic_model: Type[SAMLLMClient] = SAMLLMClient

    deployable = True
    """Whether the kind supports ``deploy`` and ``undeploy``."""

    _llmclient: Optional[LLMClient] = None

    _extensions: Optional[List[str]] = None

    _plugins: Optional[List[str]] = None

    _llmclient_api_key: Optional[LLMClientAPIKey] = None

    _name: Optional[str] = None

    _ready: bool = False

    ORMMetaModelClass = LLMClient
    """The Django ORM model that contains the resource's name and owner: :class:`LLMClient`."""

    def __init__(self, *args, **kwargs) -> None:
        """
        Initialize the broker, and log at DEBUG whether it is ready.

        :param args: The positional arguments of :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.
        :param kwargs: Its keyword arguments, e.g. ``name`` or ``manifest``.
        """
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

        ``spec.config`` is divided into sections, such as ``prompt`` and ``styles``. A manifest whose settings are
        directly in ``spec.config`` is rejected with an error that names the section of each, e.g.
        ``spec.config.prompt.appName`` for ``spec.config.appName``.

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
        The serializer class of the ``get`` command.

        :returns: :class:`~smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient.common.LLMClientSerializer`.
        """
        return LLMClientSerializer

    @property
    def llmclient(self) -> Optional[LLMClient]:
        """
        The LLMClient that the broker's user profile owns under the broker's name.

        It is read from the database once, not from the cache, and then kept. Reading it never creates an LLMClient:
        :meth:`~LLMClientBrokerCommands.apply` creates a new one inside its transaction, so that a failed apply leaves
        nothing behind.

        It duplicates :attr:`orm_instance` of the base class, by which it should be replaced.

        :returns: The LLMClient, or None if the user profile owns none of that name.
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
        Build, without saving it, the LLMClient that a manifest describes.

        :meth:`~LLMClientBrokerCommands.apply` validates and saves it inside its transaction, so that a failed apply
        rolls it back with everything else.

        :param data: The LLMClient's fields, from :meth:`~LLMClientBrokerConversion.manifest_to_django_orm`, without the
            read-only fields and the tags.
        :returns: The unsaved LLMClient, owned by the broker's user profile.
        :raises SAMLLMClientBrokerError: If the broker has no user profile.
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
        Discard the broker's cached LLMClient if the block raises an exception.

        A rollback restores the database, but not the instance that the broker cached, whose fields would then contain
        values that were not saved, or describe an LLMClient that does not exist. After this, :attr:`llmclient` reads
        the database again.

        :returns: A context manager, which is entered inside the transaction of ``apply``.
        :raises Exception: The exception that the block raised, unchanged.
        """
        try:
            yield
        except Exception:
            self._llmclient = None
            raise

    @property
    def extensions(self) -> Optional[List[str]]:
        """
        The slugs of the Extensions that are linked to the LLMClient, sorted.

        A list that is not empty is kept, and is not read again after ``apply`` changes the links.

        :returns: The slugs, or None if there is no LLMClient.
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
        The names of the Plugins that are linked to the LLMClient.

        A list that is not empty is kept, and is not read again after ``apply`` changes the links.

        :returns: The names, or None if there is no LLMClient.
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
        The link between the LLMClient and the API key that its clients must send.

        A deployed LLMClient without an active API key accepts requests that are not authenticated.

        A manifest names one API key, but ``manage.py add_api_key`` and the REST API can attach several. An active key
        then takes precedence, and the one that was attached first.

        :returns: The :class:`~smarter.apps.frontoffice.llmclient.models.LLMClientAPIKey`, or None if the LLMClient has
            no API key.
        """
        if self._llmclient_api_key:
            return self._llmclient_api_key
        attachments = LLMClientAPIKey.objects.filter(llmclient=self.llmclient)
        self._llmclient_api_key = attachments.order_by("-api_key__is_active", "pk").first()
        return self._llmclient_api_key

    @property
    def formatted_class_name(self) -> str:
        """The name of the broker's class with the instance's id, formatted for log messages."""
        class_name = f"{type(self).__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def kind(self) -> str:
        """
        The kind of the manifests that the broker accepts.

        :returns: ``LLMClient``.
        """
        return MANIFEST_KIND

    def cache_invalidations(self) -> None:
        """
        Invalidate every cached value that a change to the LLMClient makes stale.

        These are the cached LLMClient, its owner's cached list of LLMClients, and the cached links to its Plugins and
        API keys. The base class then sends the ``cache_invalidate`` signal. The LLMClient must still exist, so
        ``delete`` invalidates the caches before it deletes the row.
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
        """The Django ORM model of the resource: :class:`LLMClient`."""
        return LLMClient
