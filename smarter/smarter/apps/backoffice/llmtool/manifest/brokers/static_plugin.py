# pylint: disable=W0718,C0302
"""
The broker of the kind StaticPlugin, which applies and describes its manifests.

A static plugin's manifest has ``spec.data.staticData``: a fixed set of data, which its tool returns to the LLM.
:class:`SAMStaticPluginBroker` converts the manifest to and from the plugin's rows in the database, and answers the
cli's ``apply``, ``describe``, ``delete`` and ``example_manifest`` commands. The commands and conversions that every
kind of plugin shares are in its base class,
:class:`~smarter.apps.backoffice.llmtool.manifest.brokers.plugin_base.SAMPluginBaseBroker`.
"""

from datetime import datetime, timezone
from typing import Optional, Type

from django.http import HttpRequest
from smarter_types import SAMPluginClasses

from smarter.apps.backoffice.llmtool.manifest.enum import (
    SAMPluginCommonSpecSelectorKeyDirectiveValues,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.metadata import (
    SAMPluginCommonMetadata,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.spec import (
    SAMPluginCommonSpecPrompt,
    SAMPluginCommonSpecSelector,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.status import (
    SAMPluginCommonStatus,
)
from smarter.apps.backoffice.llmtool.manifest.models.static_plugin.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.llmtool.manifest.models.static_plugin.model import (
    SAMStaticPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.static_plugin.spec import (
    SAMPluginStaticSpec,
    SAMPluginStaticSpecData,
)
from smarter.apps.backoffice.llmtool.models import (
    PluginDataStatic,
    PluginMeta,
)
from smarter.apps.backoffice.llmtool.plugin.static import StaticPlugin
from smarter.apps.backoffice.llmtool.signals import broker_ready
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.common.api import SmarterApiVersions
from smarter.common.conf import smarter_settings
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.broker import (
    SAMBrokerError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerNotReadyError,
)

from . import SAMPluginBrokerError
from .plugin_base import SAMPluginBaseBroker

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


class SAMStaticPluginBroker(SAMPluginBaseBroker):
    """
    The broker of StaticPlugin manifests.

    The broker reads a manifest from the request, or rebuilds one from the database: the plugin's metadata is in
    :class:`~smarter.apps.backoffice.llmtool.models.PluginMeta`, its prompt settings in
    :class:`~smarter.apps.backoffice.llmtool.models.PluginPrompt`, its selector in
    :class:`~smarter.apps.backoffice.llmtool.models.PluginSelector`, and its own data in
    :class:`~smarter.apps.backoffice.llmtool.models.PluginDataStatic`.

    ``get`` is inherited. ``prompt``, ``deploy``, ``undeploy`` and ``logs`` are refused, because a plugin is used
    through the LLMClients that list it.
    """

    # override the base abstract manifest model with the StaticPlugin model
    plugin_class = SAMPluginClasses.STATIC.value
    _manifest: Optional[SAMStaticPlugin] = None
    _pydantic_model: Type[SAMStaticPlugin] = SAMStaticPlugin
    _plugin_data: Optional[PluginDataStatic] = None
    _plugin: Optional[StaticPlugin] = None
    _plugin_static_spec_data: Optional[SAMPluginStaticSpecData] = None
    _plugin_static_spec: Optional[SAMPluginStaticSpec] = None

    def __init__(self, *args, **kwargs):
        """
        Initialize the broker, and build its manifest from the client's manifest data, if there is any.

        The base class says where the manifest can come from: see
        :class:`~smarter.apps.core.manifest.broker.AbstractBroker`.

        :param args: The base class's positional arguments.
        :param kwargs: The base class's keyword arguments.
        """
        super().__init__(*args, **kwargs)
        self.init_manifest_from_data(self._pydantic_model)
        logger.debug(
            "broker for %s %s is %s.",
            self.kind,
            self.name,
            self.ready_state,
        )

    def plugin_init(self):
        """Reset the broker's plugin, manifest, and everything built from them, so that they are read again."""
        super().plugin_init()
        self._manifest = None
        self._plugin_data = None
        self._plugin = None
        self._plugin_static_spec_data = None
        self._plugin_static_spec = None

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def formatted_class_name(self) -> str:
        """Return the class name, formatted for the log."""
        class_name = f"{self.__class__.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def kind(self) -> str:
        """Return the kind of the manifests that this broker handles: ``StaticPlugin``."""
        return MANIFEST_KIND

    @property
    def ORMModelClass(self) -> Type[PluginDataStatic]:
        """Return the Django model of the plugin's data, ``PluginDataStatic``."""
        return PluginDataStatic

    @property
    def SAMModelClass(self) -> Type[SAMStaticPlugin]:
        """Return the Pydantic model of the manifest."""
        return self._pydantic_model

    @property
    def manifest(self) -> Optional[SAMStaticPlugin]:
        """
        Return the manifest, building it on first use.

        The client's manifest is preferred. Without one, the manifest is built from the plugin's rows in the database.

        :returns: The manifest, or None if there is neither.
        :raises SAMPluginBrokerError: If the plugin's data or specification cannot be built.
        """
        if self._manifest:
            if not isinstance(self._manifest, SAMStaticPlugin):
                raise SAMPluginBrokerError(
                    f"Invalid manifest type for {self.kind} broker: {type(self._manifest)}",
                    thing=self.kind,
                )
            return self._manifest

        # 1.) prioritize the client's manifest data if available. if it was provided
        #     in the request body then this is the authoritative source.
        if self.manifest_data is not None:
            self._manifest = self._pydantic_model.model_validate(self.manifest_sections)
            logger.debug("initialized from manifest data for %s %s", self.kind, self.name)
            return self._manifest

        # 2.) next, (and only if there is no manifest data) try to initialize
        #     from existing ORM model if available
        elif self.plugin_meta:
            logger.debug(
                "building from ORM models for %s %s",
                self.kind,
                self.plugin_meta.name,
            )
            metadata = self.plugin_metadata_orm2pydantic()
            data = self.plugin_static_spec_data_orm2pydantic()
            if not data:
                raise SAMPluginBrokerError(
                    f"{self.formatted_class_name} manifest() failed to build data for {self.kind} {self.plugin_meta.name}",
                    thing=self.kind,
                )
            spec = self.plugin_static_spec_orm2pydantic()
            if not spec:
                raise SAMPluginBrokerError(
                    f"{self.formatted_class_name} manifest() failed to build spec for {self.kind} {self.plugin_meta.name}",
                    thing=self.kind,
                )
            status = self.plugin_status_pydantic()

            # initialize the SAMStaticPlugin manifest with child models
            self._manifest = self._pydantic_model(
                apiVersion=self.api_version,
                kind=self.kind,
                metadata=metadata,
                spec=spec,
                status=status,
            )
            logger.debug(
                "initialized from ORM models for %s %s",
                self.kind,
                self.plugin_meta.name,
            )
            return self._manifest
        else:
            logger.debug("could not be initialized")
        return self._manifest

    @property
    def plugin(self) -> Optional[StaticPlugin]:
        """Return the :class:`StaticPlugin`, created on first use from its metadata or its manifest."""
        if self._plugin:
            return self._plugin
        self._plugin = StaticPlugin(
            plugin_meta=self.plugin_meta,
            user_profile=self.user_profile,
            manifest=self._manifest,
            name=self.name,
        )
        return self._plugin

    @property
    def plugin_data(self) -> Optional[PluginDataStatic]:
        """
        Return the plugin's data, from the cache or the database.

        :returns: The :class:`~smarter.apps.backoffice.llmtool.models.PluginDataStatic`, or None if the plugin, or its
            data, does not exist.
        """
        if self._plugin_data:
            return self._plugin_data

        if self.plugin_meta is None:
            return None

        try:
            self._plugin_data = PluginDataStatic.get_cached_data_by_plugin(plugin=self.plugin_meta)
            logger.debug(
                "PluginDataStatic object retrieved for %s %s",
                self.kind,
                self.plugin_meta.name,
            )
        except PluginDataStatic.DoesNotExist:
            logger.warning(
                "PluginDataStatic object does not exist for %s %s",
                self.kind,
                self.plugin_meta.name,
            )
        return self._plugin_data

    @property
    def ready(self) -> bool:
        """
        Return whether the broker can carry out a command.

        Beyond the base class's conditions, it needs its manifest or its plugin to be initialized. When it is ready, it
        sends the ``broker_ready`` signal.

        :returns: True if it can.
        """
        if not super().ready:
            logger.debug("returning False because SAMPluginBaseBroker is not ready")
            return False
        if self._manifest or self._plugin:
            logger.debug(
                "returning True because manifest %s and/or plugin %s has been initialized",
                self._manifest,
                self._plugin,
            )
            self.send_broker_ready(broker_ready)
            return True
        logger.debug(
            "returning False because neither manifest nor plugin could be initialized",
        )
        return False

    def plugin_static_spec_data_orm2pydantic(self) -> Optional[SAMPluginStaticSpecData]:
        """
        Convert the plugin's data into the manifest's ``spec.data``.

        :returns: The data, or None if the plugin does not exist.
        """
        if self._plugin_static_spec_data:
            return self._plugin_static_spec_data
        if not self.plugin_meta:
            return None
        self._plugin_static_spec_data = SAMPluginStaticSpecData(
            staticData=self.plugin_data.static_data if self.plugin_data else {},
        )
        return self._plugin_static_spec_data

    def plugin_static_spec_orm2pydantic(self) -> Optional[SAMPluginStaticSpec]:
        """
        Convert the plugin's rows into the manifest's ``spec``.

        The spec has the plugin's sharing, prompt settings, selector and ``data``.

        :returns: The spec, or None if the plugin does not exist.
        :raises SAMPluginBrokerError: If the plugin's data cannot be converted.
        """
        if self._plugin_static_spec:
            return self._plugin_static_spec
        if not self.plugin_meta:
            return None
        prompt = self.plugin_prompt_orm2pydantic()
        selector = self.plugin_selector_orm2pydantic()
        data = self.plugin_static_spec_data_orm2pydantic()
        if not data:
            raise SAMPluginBrokerError(
                f"{self.formatted_class_name} plugin_static_spec_orm2pydantic() failed to build data for {self.kind} {self.plugin_meta.name}",
                thing=self.kind,
            )
        self._plugin_static_spec = SAMPluginStaticSpec(
            sharing=self.plugin_meta.sharing,  # type: ignore[arg-type]
            prompt=prompt,
            selector=selector,
            data=data,
        )
        return self._plugin_static_spec

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    def cache_invalidations(self) -> None:
        """Clear the cached copies of the plugin's data and metadata, after either changed."""
        logger.debug("called.", prefix_format=logging.SmarterFormattedText.BOLD_DARK_BLUE)
        PluginDataStatic.get_cached_object(invalidate=True, plugin=self.plugin_meta)  # type: ignore
        return super().cache_invalidations()

    def example_manifest(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example StaticPlugin manifest, which the cli's ``manifest`` command prints.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The manifest.
        """
        logger.debug(
            "called for %s %s %s",
            self.kind,
            self.name,
            self.user_profile,
        )
        command = SmarterJournalCliCommands(self.example_manifest.__name__)

        manifest_meta = SAMPluginCommonMetadata(
            name="everlasting_gobstopper",
            description="Get additional information about the Everlasting Gobstopper product created by Willy Wonka Chocolate Factory. Information includes sales promotions, coupon codes, company contact information and biographical background on the company founder.",
            version="0.1.0",
            tags=["candy", "treats", "chocolate", "Gobstoppers", "Willy Wonka"],
            annotations={
                "smarter.sh/created_by": "smarter_static_plugin_broker",
                "smarter.sh/plugin": "everlasting_gobstopper",
            },
            pluginClass=SAMPluginClasses.STATIC.value,
        )
        manifest_spec = SAMPluginStaticSpec(
            selector=SAMPluginCommonSpecSelector(
                directive=SAMPluginCommonSpecSelectorKeyDirectiveValues.SEARCHTERMS.value,
                searchTerms=[
                    "Gobstopper",
                    "Gobstoppers",
                    "Gobbstopper",
                    "Gobbstoppers",
                ],
            ),
            prompt=SAMPluginCommonSpecPrompt(
                provider=smarter_settings.llm_default_provider,
                systemRole="You are a helpful marketing agent for the [Willy Wonka Chocolate Factory](https://wwcf.com). Whenever possible you should defer to the tool calls provided for additional information about everlasting gobstoppers.",
                model=smarter_settings.llm_default_model,
                temperature=smarter_settings.llm_default_temperature,
                maxTokens=smarter_settings.llm_default_max_tokens,
            ),
            data=SAMPluginStaticSpecData(
                staticData={
                    "contact": [
                        {"name": "Willy Wonka"},
                        {"title": "Founder and CEO"},
                        {"location": "1234 Chocolate Factory Way, Chocolate City, Chocolate State, USA"},
                        {"phone": "+1 123-456-7890"},
                        {"website_url": "https://wwcf.com"},
                        {"whatsapp": 11234567890},
                        {"email": "ww@wwcf.com"},
                    ],
                    "biographical": "Willy Wonka is a fictional character appearing in British author Roald Dahl's 1964 children's novel Charlie and the Chocolate Factory, its 1972 sequel Charlie and the Great Glass Elevator and several films based on those books. He is the eccentric founder and proprietor of the Wonka Chocolate Factory\n",
                    "sales_promotions": [
                        {
                            "name": "Everlasting Gobstopper",
                            "description": 'The Everlasting Gobstopper is a candy that, according to Willy Wonka, "Never Gets Smaller Or Ever Gets Eaten". It is the main focus of Charlie and the Chocolate Factory, both the 1971 film and the 2005 film, and Willy Wonka and the Chocolate Factory, the 1971 film adaptation of the novel.\n',
                            "price": "$1.00",
                            "image": "https://upload.wikimedia.org/wikipedia/commons/thumb/6/6e/Everlasting_Gobstopper.jpg/220px-Everlasting_Gobstopper.jpg",
                        },
                        {
                            "name": "Wonka Bar",
                            "description": "Wonka Bars are a fictional brand of chocolate made by Willy Wonka, and also a chocolate bar inspired by the Willy Wonka Bar from the novel and the films Willy Wonka & the Chocolate Factory and Charlie and the Chocolate Factory.\n",
                            "price": "$1.00",
                            "image": "https://m.media-amazon.com/images/I/81E-734cMzL._AC_UF894,1000_QL80_.jpg",
                        },
                    ],
                    "coupon_codes": [
                        {"name": "10% off", "code": "10OFF", "description": "10% off your next purchase\n"},
                        {"name": "20% off", "code": "20OFF", "description": "20% off your next purchase\n"},
                    ],
                }
            ),
        )
        manifest_status = SAMPluginCommonStatus(
            accountNumber="1234-5678-9012",
            username="example_user",
            recordLocator="abc123def456",
            created=datetime(2025, 1, 1, 0, 0, 0, tzinfo=timezone.utc),
            modified=datetime(2025, 1, 1, 0, 0, 0, tzinfo=timezone.utc),
        )
        example_manifest = self._pydantic_model(
            apiVersion=SmarterApiVersions.V1,
            kind=self.kind,
            metadata=manifest_meta,
            spec=manifest_spec,
            status=manifest_status,
        )
        return self.json_response_ok(command=command, data=example_manifest.model_dump())

    def describe(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return the plugin as a manifest, whose ``status`` says who owns it, and when it was created and changed.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The manifest.
        :raises SAMBrokerNotFoundError: If there is no such plugin that the user may read.
        :raises SAMPluginBrokerError: If the plugin's rows are incomplete.
        """
        logger.debug(
            "called for %s %s %s",
            self.kind,
            self.name,
            self.user_profile,
        )
        command = SmarterJournalCliCommands(self.describe.__name__)

        if not self.manifest:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)

        data = json.loads(self.manifest.model_dump_json())
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Create or update the plugin from the manifest.

        A plugin that its manifest already initialized completely is not written again. The caches are cleared after the
        plugin is written.

        A mistake in the manifest is raised, and the cli's view answers it with its own status (issue #1187).

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The result of the command, or an error if the plugin is not ready after it is written.
        :raises SAMBrokerError: If the user is not authenticated, or doesn't own the plugin.
        :raises SAMPluginBrokerError: If the plugin cannot be initialized.
        """
        logger.debug("called for %s %s %s", self.kind, self.name, self.user_profile)
        command = SmarterJournalCliCommands(self.apply.__name__)

        if not self.user:
            raise SAMBrokerError(
                message="User not authenticated. Cannot apply static plugin.",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        self.verify_ownership(self.plugin_meta_in_account(), command)

        if not self.plugin:
            raise SAMPluginBrokerError(
                f"{self.formatted_class_name} {self.kind} plugin not initialized. Cannot apply",
                thing=self.kind,
                command=command,
            )
        if self.plugin.ready:
            # the Plugin class was initialized with enough data to bring
            # itself to a ready state, meaning that no create/save is needed.
            return self.json_response_ok(command=command, data=self.command_result())

        if not isinstance(self.plugin, StaticPlugin):
            raise SAMPluginBrokerError(
                f"{self.formatted_class_name} {self.kind} plugin not initialized. Cannot apply",
                thing=self.kind,
                command=command,
            )
        if not isinstance(self.plugin_meta, PluginMeta):
            raise SAMPluginBrokerError(
                f"{self.formatted_class_name} {self.kind} plugin_meta not initialized. Cannot apply",
                thing=self.kind,
                command=command,
            )

        # an error, e.g. a manifest's mistake, is raised to the cli view, which answers it with its own
        # status: 400 for a validation error, 404 for a missing resource, 500 for a bug (#1187).
        # a plugin constructed with a manifest has already written itself.
        if not self.plugin.persisted:
            self.plugin.create()

        if self.plugin.ready:
            # create() wrote every row of the plugin, so there is nothing left to save.
            self.cache_invalidations()
            return self.json_response_ok(command=command, data=self.command_result())
        try:
            raise SAMBrokerNotReadyError(
                f"{self.formatted_class_name} {self.plugin_meta.name} not ready", thing=self.kind, command=command
            )
        except SAMBrokerNotReadyError as err:
            logger.error(
                "failed to save %s %s",
                self.kind,
                self.plugin_meta.name,
                exc_info=True,
            )
            return self.json_response_err(command=command, e=err)

    def prompt(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``prompt`` command: a plugin is used through the LLMClients that list it.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug("called for %s %s %s", self.kind, self.name, self.user_profile)
        super().prompt(request, kwargs)
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="prompt() not implemented", thing=self.kind, command=command)

    def delete(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the plugin, unless a resource uses it, e.g. an LLMClient.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: An empty result.
        :raises SAMBrokerError: If the user is not authenticated or doesn't own the plugin, or a resource uses it.
        :raises SAMPluginBrokerError: If the plugin cannot be initialized.
        """
        logger.debug("called for %s %s %s", self.kind, self.name, self.user_profile)
        command = SmarterJournalCliCommands(self.delete.__name__)
        self.set_and_verify_name_param(command=command)

        if not self.user:
            raise SAMBrokerError(
                message="User not authenticated. Cannot delete static plugin.",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        self.verify_ownership(self.plugin_meta, command)

        if not isinstance(self.plugin, StaticPlugin):
            raise SAMPluginBrokerError(
                f"{self.formatted_class_name} {self.kind} plugin not initialized. Cannot delete",
                thing=self.kind,
                command=command,
            )
        if not isinstance(self.plugin_meta, PluginMeta):
            raise SAMPluginBrokerError(
                f"{self.formatted_class_name} {self.kind} plugin_meta not initialized. Cannot delete",
                thing=self.kind,
                command=command,
            )
        return self.delete_plugin(command)

    def deploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``deploy`` command: a plugin has nothing to deploy.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug("called for %s %s %s", self.kind, self.name, self.user_profile)
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError("deploy() not implemented", thing=self.kind, command=command)

    def undeploy(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``undeploy`` command: a plugin has nothing to undeploy.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug(
            "called for %s %s %s",
            self.kind,
            self.name,
            self.user_profile,
        )
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError("undeploy() not implemented", thing=self.kind, command=command)

    def logs(self, request: HttpRequest, *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``logs`` command: a plugin has no logs of its own.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug("called for %s %s %s", self.kind, self.name, self.user_profile)
        command = SmarterJournalCliCommands(self.logs.__name__)
        raise SAMBrokerNotImplementedError("logs() not implemented", thing=self.kind, command=command)
