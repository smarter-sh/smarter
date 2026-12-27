# pylint: disable=W0718
"""
The broker of the kind SqlPlugin, which applies and describes its manifests.

A SQL plugin's manifest has a SqlConnection and ``spec.sqlData``: the query that its tool runs, and the query's
parameters. :class:`SAMSqlPluginBroker` converts the manifest to and from the plugin's rows in the database, and answers
the cli's ``apply``, ``describe``, ``delete`` and ``example_manifest`` commands. The commands and conversions that every
kind of plugin shares are in its base class,
:class:`~smarter.apps.backoffice.llmtool.manifest.brokers.plugin_base.SAMPluginBaseBroker`.
"""

from typing import TYPE_CHECKING, Optional, Type

from smarter_types import SAMPluginClasses

from smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.model import (
    SAMSqlPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.spec import (
    Parameter,
    SAMSqlPluginSpec,
    SqlData,
    TestValue,
)
from smarter.apps.backoffice.llmtool.models import PluginDataSql, PluginMeta
from smarter.apps.backoffice.llmtool.plugin.database import SqlPlugin
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.broker import (
    SAMBrokerError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerNotReadyError,
)
from smarter.lib.manifest.enum import SAMKeys

from . import SAMPluginBrokerError
from .plugin_base import SAMPluginBaseBroker

if TYPE_CHECKING:
    from django.http import HttpRequest


logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


class SAMSqlPluginBroker(SAMPluginBaseBroker):
    """
    The broker of SqlPlugin manifests.

    The broker reads a manifest from the request, or rebuilds one from the database: the plugin's metadata is in
    :class:`~smarter.apps.backoffice.llmtool.models.PluginMeta`, its prompt settings in
    :class:`~smarter.apps.backoffice.llmtool.models.PluginPrompt`, its selector in
    :class:`~smarter.apps.backoffice.llmtool.models.PluginSelector`, and its own data in
    :class:`~smarter.apps.backoffice.llmtool.models.PluginDataSql`.

    ``get`` is inherited. ``prompt``, ``deploy``, ``undeploy`` and ``logs`` are refused, because a plugin is used
    through the LLMClients that list it.
    """

    # override the base abstract manifest model with the Plugin model
    plugin_class = SAMPluginClasses.SQL.value
    _manifest: Optional[SAMSqlPlugin] = None
    _pydantic_model: Type[SAMSqlPlugin] = SAMSqlPlugin
    _plugin: Optional[SqlPlugin] = None
    _plugin_meta: Optional[PluginMeta] = None
    _plugin_data: Optional[PluginDataSql] = None
    _sql_plugin_spec: Optional[SAMSqlPluginSpec] = None
    _sql_data: Optional[SqlData] = None

    def __init__(self, *args, **kwargs) -> None:
        """
        Initialize the broker.

        :param args: The base class's positional arguments.
        :param kwargs: The base class's keyword arguments.
        """
        super().__init__(*args, **kwargs)
        logger.debug(
            "broker for %s %s is %s.",
            self.kind,
            self.name,
            self.ready_state,
        )

    def plugin_init(self) -> None:
        """Reset the broker's plugin, manifest, and everything built from them, so that they are read again."""
        super().plugin_init()
        self._manifest = None
        self._plugin = None
        self._plugin_meta = None
        self._plugin_data = None
        self._sql_plugin_spec = None
        self._sql_data = None

    ###########################################################################
    # Smarter abstract property implementations
    ###########################################################################
    @property
    def formatted_class_name(self) -> str:
        """Return the class name, formatted for the log."""
        class_name = f"{SAMSqlPluginBroker.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    @property
    def ORMModelClass(self) -> Type[PluginDataSql]:
        """Return the Django model of the plugin's data, ``PluginDataSql``."""
        return PluginDataSql

    @property
    def SAMModelClass(self) -> Type[SAMSqlPlugin]:
        """Return the Pydantic model of the manifest."""
        return SAMSqlPlugin

    @property
    def kind(self) -> str:
        """Return the kind of the manifests that this broker handles: ``SqlPlugin``."""
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMSqlPlugin]:
        """
        Return the manifest, building it on first use.

        The client's manifest is preferred. Without one, the manifest is built from the plugin's rows in the database.

        :returns: The manifest, or None if there is neither.
        :raises SAMPluginBrokerError: If the plugin's data or specification cannot be built.
        """

        if self._manifest:
            if not isinstance(self._manifest, SAMSqlPlugin):
                raise SAMPluginBrokerError(
                    f"Invalid manifest type for {self.kind} broker: {type(self._manifest)}",
                    thing=self.kind,
                )
            return self._manifest
        # 1.) prioritize the client's manifest data if available. if it was provided
        #     in the request body then this is the authoritative source.
        if self.manifest_data is not None:
            sections = self.manifest_sections
            sections[SAMKeys.STATUS.value] = self.manifest_status or None
            self._manifest = SAMSqlPlugin.model_validate(sections)
        # 2.) next, (and only if there is no manifest data) try to initialize
        #     from existing Account model if available
        elif self._plugin_meta:
            metadata = self.plugin_metadata_orm2pydantic()
            sql_data = self.plugin_data_orm2pydantic()
            if not sql_data:
                raise SAMPluginBrokerError(
                    f"{self.formatted_class_name} manifest() failed to build sql_data for {self.kind} {self._plugin_meta.name}",
                    thing=self.kind,
                )
            spec = self.plugin_sql_spec_orm2pydantic()
            if not spec:
                raise SAMPluginBrokerError(
                    f"{self.formatted_class_name} manifest() failed to build spec for {self.kind} {self._plugin_meta.name}",
                    thing=self.kind,
                )
            status = self.plugin_status_pydantic()

            # build the manifest from the
            self._manifest = SAMSqlPlugin(
                apiVersion=self.api_version,
                kind=self.kind,
                metadata=metadata,
                spec=spec,
                status=status,
            )
            return self._manifest
        else:
            logger.debug("could not be initialized")
        return self._manifest

    @property
    def plugin(self) -> Optional[SqlPlugin]:
        """Return the :class:`SqlPlugin`, created on first use from its metadata or its manifest."""
        if self._plugin:
            return self._plugin
        self._plugin = SqlPlugin(
            plugin_meta=self.plugin_meta,
            user_profile=self.user_profile,
            manifest=self._manifest,
            name=self.name,
        )
        return self._plugin

    @property
    def plugin_data(self) -> Optional[PluginDataSql]:
        """
        Return the plugin's data, from the cache or the database.

        :returns: The :class:`~smarter.apps.backoffice.llmtool.models.PluginDataSql`, or None if the plugin, or its
            data, does not exist.
        """
        if self._plugin_data:
            return self._plugin_data

        if self.plugin_meta is None:
            logger.warning(
                "could not be retrieved because plugin_meta is None",
            )
            return None

        self._plugin_data = PluginDataSql.get_cached_data_by_plugin(plugin=self.plugin_meta)
        if not self._plugin_data:
            logger.warning(
                "could not be found for %s %s",
                self.kind,
                self.plugin_meta.name,
            )
        return self._plugin_data

    def plugin_sql_spec_orm2pydantic(self) -> Optional[SAMSqlPluginSpec]:
        """
        Convert the plugin's rows into the manifest's ``spec``.

        The spec has the plugin's sharing, prompt settings, selector, connection and ``sqlData``. A deleted connection
        is given as ``missing connection``.

        :returns: The spec, or None if the plugin does not exist.
        :raises SAMPluginBrokerError: If the plugin's data cannot be converted.
        """
        if self._sql_plugin_spec:
            return self._sql_plugin_spec
        if not self.plugin_meta:
            logger.warning(
                "could not be built for %s %s because plugin_meta is None",
                self.kind,
                self.manifest.metadata.name if self.manifest and self.manifest.metadata else "<-- Missing Name -->",
            )
            return None
        selector = self.plugin_selector_orm2pydantic()
        prompt = self.plugin_prompt_orm2pydantic()
        data = self.plugin_data_orm2pydantic()
        if not data:
            raise SAMPluginBrokerError(
                f"{self.formatted_class_name} plugin_static_spec_orm2pydantic() failed to build data for {self.kind} {self.plugin_meta.name}",
                thing=self.kind,
            )
        self._sql_plugin_spec = SAMSqlPluginSpec(
            sharing=self.plugin_meta.sharing,  # type: ignore[arg-type]
            selector=selector,
            prompt=prompt,
            connection=(
                self.plugin_data.connection.name
                if self.plugin_data and self.plugin_data.connection
                else "missing connection"
            ),
            sqlData=data,
        )
        return self._sql_plugin_spec

    def plugin_data_orm2pydantic(self) -> Optional[SqlData]:
        """
        Convert the plugin's data into the manifest's ``spec.sqlData``.

        The parameters are stored as the JSON Schema that OpenAI's function calling uses, and the manifest lists them
        one by one:

        .. code-block:: python

            stored = {
                "type": "object",
                "required": ["username"],
                "properties": {"username": {"type": "string", "description": "The username to query."}},
            }
            manifest = [Parameter(name="username", type="string", description="The username to query.", required=True)]

        :returns: The data, or None if the plugin does not exist.
        :raises SAMPluginBrokerError: If the parameters or the test values don't have the expected form.
        """
        if not self.plugin_meta:
            return None

        parameters: list[Parameter] = []
        orm_parameters = self.plugin_data.parameters if self.plugin_data else {}
        if not isinstance(orm_parameters, dict):
            raise SAMPluginBrokerError(
                f"{self.formatted_class_name} plugin_data_orm2pydantic() expected parameters to be a dict for {self.kind} {self.plugin_meta.name} but got {type(orm_parameters)}: {orm_parameters}",
                thing=self.kind,
            )

        # Handle OpenAPI-style parameter schema
        # Example: {
        #   'type': 'object',
        #   'required': ['username'],
        #   'properties': { ... }
        # }
        required_fields = orm_parameters.get("required", [])
        properties = orm_parameters.get("properties", {})
        for name, prop in properties.items():
            parameters.append(
                Parameter(
                    name=name,
                    type=prop.get("type", "string"),
                    description=prop.get("description"),
                    required=name in required_fields,
                    enum=prop.get("enum"),
                    default=prop.get("default"),
                )
            )
        test_values: list[TestValue] = []
        # a manifest may leave testValues out, which the ORM saves as null.
        orm_test_values = self.plugin_data.test_values if self.plugin_data else None
        if orm_test_values is None:
            orm_test_values = []
        if not isinstance(orm_test_values, list):
            raise SAMPluginBrokerError(
                f"{self.formatted_class_name} plugin_data_orm2pydantic() expected test_values to be a list for {self.kind} {self.plugin_meta.name} but got {type(orm_test_values)}: {orm_test_values}",
                thing=self.kind,
            )
        for test_value in orm_test_values:
            logger.info("processing test_value: %s", test_value)
            # example:  {'name': 'username', 'value': 'admin'}
            if not isinstance(test_value, dict):
                raise SAMPluginBrokerError(
                    f"{self.formatted_class_name} plugin_data_orm2pydantic() expected each test_value to be a dict for {self.kind} {self.plugin_meta.name} but got {type(test_value)}: {test_value}",
                    thing=self.kind,
                )
            if "name" not in test_value or "value" not in test_value:
                raise SAMPluginBrokerError(
                    f"{self.formatted_class_name} plugin_data_orm2pydantic() expected each test_value to have 'name' and 'value' keys for {self.kind} {self.plugin_meta.name} but got: {test_value}",
                    thing=self.kind,
                )
            test_values.append(
                TestValue(
                    name=test_value.get("name"),  # type: ignore
                    value=test_value.get("value"),  # type: ignore
                )
            )
        self._sql_data = SqlData(
            sqlQuery=self.plugin_data.sql_query if self.plugin_data else "",
            access="write" if self.plugin_data and self.plugin_data.writes else "read",
            parameters=parameters,
            testValues=test_values,
            limit=self.plugin_data.limit if self.plugin_data else 0,
        )
        return self._sql_data

    ###########################################################################
    # Smarter manifest abstract method implementations
    ###########################################################################
    def cache_invalidations(self) -> None:
        """Clear the cached copies of the plugin's data and metadata, after either changed."""
        logger.debug("called.", prefix_format=logging.SmarterFormattedText.BOLD_DARK_BLUE)
        if self.plugin:
            PluginDataSql.get_cached_object(invalidate=True, plugin=self.plugin)  # type: ignore
        return super().cache_invalidations()

    def example_manifest(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Return an example SqlPlugin manifest, which the cli's ``manifest`` command prints.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The manifest.
        """
        logger.debug(
            "called for %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.example_manifest.__name__)
        data = SqlPlugin.example_manifest(kwargs=kwargs)
        return self.json_response_ok(command=command, data=data)

    def describe(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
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
            "called for %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.describe.__name__)

        if not self.manifest:
            raise SAMBrokerNotFoundError(f"{self.kind} {self.name} not found", thing=self.kind, command=command)
        data = json.loads(self.manifest.model_dump_json())
        return self.json_response_ok(command=command, data=data)

    def apply(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Create or update the plugin from the manifest.

        The plugin writes itself as it is constructed from the manifest. The caches are cleared after that.

        A mistake in the manifest is raised, and the cli's view answers it with its own status (issue #1187).

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The result of the command, or an error if the plugin is not ready after it is written.
        :raises SAMBrokerError: If the user doesn't own the plugin.
        :raises SAMPluginBrokerError: If the broker has no manifest, or the plugin cannot be initialized.
        """
        logger.debug(
            "called for %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.apply.__name__)

        if not isinstance(self.manifest, SAMSqlPlugin):
            raise SAMPluginBrokerError(
                f"{self.formatted_class_name} {self.plugin_meta.name if self.plugin_meta else '<-- Missing Name -->'} manifest is not set",
                thing=self.kind,
                command=command,
            )
        self.verify_ownership(self.plugin_meta_in_account(), command)
        # an error, e.g. a manifest's mistake, is raised to the cli view, which answers it with its own
        # status: 400 for a validation error, 404 for a missing resource, 500 for a bug (#1187).
        self._plugin = SqlPlugin(
            user_profile=self.user_profile,
            manifest=self.manifest,
        )
        if not isinstance(self.plugin, SqlPlugin):
            raise SAMPluginBrokerError(
                f"{self.formatted_class_name} {self.plugin_meta.name if self.plugin_meta else '<-- Missing Name -->'} is not a SqlPlugin",
                thing=self.kind,
                command=command,
            )
        # a plugin constructed with a manifest has already written itself.
        if not self.plugin.persisted:
            self.plugin.create()

        if self.plugin.ready:
            # create() wrote every row of the plugin, so there is nothing left to save.
            self.cache_invalidations()
            return self.json_response_ok(command=command, data=self.command_result())
        try:
            raise SAMBrokerNotReadyError(
                f"{self.formatted_class_name} {self.plugin_meta.name if self.plugin_meta else self.kind or "SqlPlugin"} not ready",
                thing=self.kind,
                command=command,
            )
        except SAMBrokerNotReadyError as err:
            return self.json_response_err(command=command, e=err)

    def prompt(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``prompt`` command: a plugin is used through the LLMClients that list it.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug(
            "called for %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.prompt.__name__)
        raise SAMBrokerNotImplementedError(message="prompt() not implemented", thing=self.kind, command=command)

    def delete(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Delete the plugin, unless a resource uses it, e.g. an LLMClient.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: An empty result.
        :raises SAMBrokerError: If the user is not authenticated or doesn't own the plugin, or a resource uses it.
        :raises SAMPluginBrokerError: If the plugin cannot be initialized.
        """
        logger.debug(
            "called for %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.delete.__name__)
        if not self.user:
            raise SAMBrokerError(
                message="User not authenticated. Cannot delete sql plugin.",
                thing=self.kind,
                command=command,
            )
        self.verify_ownership(self.plugin_meta, command)

        self.set_and_verify_name_param(command=command)
        if not isinstance(self.plugin, SqlPlugin):
            raise SAMPluginBrokerError(
                f"{self.formatted_class_name} {self.plugin_meta.name if self.plugin_meta else '<-- Missing Name -->'} delete() not implemented for {self.kind}",
                thing=self.kind,
                command=command,
            )
        if not isinstance(self.plugin_meta, PluginMeta):
            raise SAMPluginBrokerError(
                f"{self.formatted_class_name} <-- Missing Name --> delete() not implemented for {self.kind}",
                thing=self.kind,
                command=command,
            )
        return self.delete_plugin(command)

    def deploy(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``deploy`` command: a plugin has nothing to deploy.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug(
            "called for %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.deploy.__name__)
        raise SAMBrokerNotImplementedError("deploy() not implemented", thing=self.kind, command=command)

    def undeploy(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``undeploy`` command: a plugin has nothing to undeploy.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug(
            "called for %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.undeploy.__name__)
        raise SAMBrokerNotImplementedError("undeploy() not implemented", thing=self.kind, command=command)

    def logs(self, request: "HttpRequest", *args, **kwargs) -> SmarterJournaledJsonResponse:
        """
        Refuse the ``logs`` command: a plugin has no logs of its own.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: Never.
        :raises SAMBrokerNotImplementedError: Always.
        """
        logger.debug(
            "called for %s %s args: %s kwargs: %s",
            self.kind,
            self.name,
            args,
            kwargs,
        )
        command = SmarterJournalCliCommands(self.logs.__name__)
        raise SAMBrokerNotImplementedError("logs() not implemented", thing=self.kind, command=command)
