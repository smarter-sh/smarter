"""
A PLugin that uses a remote SQL database server to retrieve its return data.

.. note::

    This is a complex AI resource that exists within the following class hierarchy

    1. Smarter Secret: The authentication credential for the remote SQL database connection.
    2. Smarter SQL Connection: The complete connection configuration to the remote SQL database server (host, port, secret, ssh key, username, etc.).
    3. Smarter SQL Plugin: The plugin that defines the SQL query and it's parameters to run against the remote SQL database server.
    4. Smarter LLMClient: The prompting resource (LLMClient, Agent, Workflow unit, etcetera) that includes the SQL Plugin.

The Stackademy example project's SQL Plugin is built from these four resources. Their manifests are in
the `smarter-sh/stackademy <https://github.com/smarter-sh/stackademy>`__ repository:

- `data/manifests/website/secrets/stackademy-catalog-db-password.yaml <https://github.com/smarter-sh/stackademy/blob/main/data/manifests/website/secrets/stackademy-catalog-db-password.yaml>`__
- `data/manifests/website/connections/sql/stackademy-catalog-db.yaml <https://github.com/smarter-sh/stackademy/blob/main/data/manifests/website/connections/sql/stackademy-catalog-db.yaml>`__
- `data/manifests/website/plugins/sql/stackademy-sql.yaml <https://github.com/smarter-sh/stackademy/blob/main/data/manifests/website/plugins/sql/stackademy-sql.yaml>`__
- `data/manifests/website/llm-clients/stackademy-sql.yaml <https://github.com/smarter-sh/stackademy/blob/main/data/manifests/website/llm-clients/stackademy-sql.yaml>`__
"""

import re
from datetime import datetime
from typing import Any, Optional, Type, Union

from cache_results import cache_results
from smarter_types import SAMPluginClasses

from smarter.apps.backoffice.connection.models import SqlConnection
from smarter.apps.backoffice.llmtool.const import PluginCacheTtl
from smarter.apps.backoffice.llmtool.end_user import (
    USER_ID_PARAMETER,
    USER_ID_PLACEHOLDER,
    mentions_user_id,
)
from smarter.apps.backoffice.llmtool.manifest.enum import (
    SAMPluginCommonSpecSelectorKeyDirectiveValues,
)
from smarter.apps.backoffice.llmtool.manifest.models.common import (
    Parameter,
    ParameterType,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.metadata import (
    SAMPluginCommonMetadata,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.model import (
    SAMPluginCommon,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.spec import (
    SAMPluginCommonSpecPrompt,
    SAMPluginCommonSpecSelector,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.status import (
    SAMPluginCommonStatus,
)
from smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.model import (
    SAMSqlPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.spec import (
    SAMSqlPluginSpec,
    SqlData,
    TestValue,
)
from smarter.apps.backoffice.llmtool.models import PluginDataSql, PluginMeta
from smarter.apps.backoffice.llmtool.serializers import PluginSqlSerializer
from smarter.apps.core.account.utils.hierarchy import resolve_by_name_or_none
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.common.api import SmarterApiVersions
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterConfigurationError
from smarter.common.utils import to_snake_case
from smarter.lib import json, logging
from smarter.lib.django import waffle
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.broker.error_classes import SAMBrokerNotFoundError
from smarter.lib.manifest.enum import SAMKeys
from smarter.lib.typing import SmarterDictType

from .base import PluginBase, SmarterPluginError
from .request import SQL_PLUGIN_REQUEST_SIGNALS, PluginRequest


# pylint: disable=W0613
def should_log(level):
    """Check if logging should be done based on the waffle switch."""
    return waffle.switch_is_active(SmarterWaffleSwitches.PLUGIN_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)
MAX_SQL_QUERY_LENGTH = 1000  # Maximum length of SQL query to prevent excessive load on the database


class SmarterSqlPluginError(SmarterPluginError):
    """Base class for all SQL plugin errors."""


def sql_value(val: Any, backslash_escapes: bool) -> str:
    """
    Return a value as a SQL literal.

    :param val: The value.
    :param backslash_escapes: Whether the database treats a backslash in a string as an escape character.
    :returns: e.g. ``NULL``, ``TRUE``, ``42`` or ``'O''Brien'``.
    """
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    if isinstance(val, (int, float)):
        return str(val)
    # everything else is quoted as a string literal. json encode lists and dicts
    # rather than interpolating their raw python repr into the query.
    if not isinstance(val, str):
        val = json.dumps(val)
    if backslash_escapes:
        # MySQL and MariaDB treat backslash as an escape character inside string
        # literals, which would otherwise allow a value to escape its closing quote.
        val = val.replace("\\", "\\\\")
    # Escape single quotes for SQL
    return "'" + val.replace("'", "''") + "'"


def interpolate(sql: str, params: SmarterDictType, user_id: Optional[str], backslash_escapes: bool) -> str:
    """
    Replace the placeholders of a SQL query, e.g. ``{max_cost}``, with values.

    :param sql: The query, from the plugin's manifest.
    :param params: The LLM's arguments. One that is missing is ``NULL``.
    :param user_id: The id of the chat's signed-in user, for ``{smarter_user_id}``, whatever the LLM passed for it. None
        leaves that placeholder as it is, for a query that is logged or is part of a cache key.
    :param backslash_escapes: See :func:`sql_value`.
    :returns: The query.
    """

    def replacement(match: re.Match[str]) -> str:
        name = match.group(1)
        if name != USER_ID_PARAMETER:
            return sql_value(params.get(name), backslash_escapes)
        if user_id is None:
            return USER_ID_PLACEHOLDER
        return sql_value(user_id, backslash_escapes)

    # \{(\w+)\} means "a name of letters, digits and underscores, in braces". group(1) is the name.
    return re.sub(r"\{(\w+)\}", replacement, sql)


class SqlPlugin(PluginBase):
    """
    Implements a plugin that executes SQL queries on a remote SQL database server to retrieve data.

    This class provides the logic for integrating SQL-based plugins into the Smarter platform. It supports
    manifest-driven configuration, parameter validation, and secure query execution. The plugin can be
    instantiated from either a manifest (Pydantic model) or an existing Django ORM instance.

    Key Features:

        - Accepts plugin configuration via manifest or ORM model.
        - Validates and recasts parameter definitions to conform to OpenAI function calling schema.
        - Interpolates user-provided arguments into SQL queries, with basic escaping for safety.
        - Executes queries using a remote SQL connection and returns results in JSON format.
        - Handles errors related to configuration, connection, and query execution.
        - Provides example manifest generation for testing and documentation.

    Usage:

        - Instantiate with a manifest or ORM model.
        - Use `tool_call_fetch_plugin_response()` to execute SQL queries with arguments from OpenAI tool calls.
        - Use `plugin_data_django_model` to convert manifest data to a Django ORM-compatible dictionary.
        - Use `example_manifest()` to generate a sample manifest for this plugin type.

    .. note::

        - SQL queries are interpolated using simple string replacement; ensure queries are safe and parameterized.
        - The maximum query length is limited to prevent excessive database load.
        - Logging is controlled via feature switches and log level settings.

    .. seealso::

        - OpenAI Function Calling: https://platform.openai.com/docs/guides/function-calling?api-mode=prompt
        - Smarter Plugin Manifest Documentation
    """

    SAMPluginType = SAMSqlPlugin

    _manifest: Optional[SAMSqlPlugin] = None
    _metadata_class = SAMPluginClasses.SQL.value
    _plugin_data: PluginDataSql | None = None
    _plugin_data_serializer: PluginSqlSerializer | None = None

    def __init__(
        self,
        *args,
        manifest: Optional[SAMPluginCommon] = None,
        **kwargs,
    ):
        super().__init__(*args, manifest=manifest, **kwargs)

    @property
    def kind(self) -> str:
        """
        Returns the kind identifier for this plugin.

        This property provides the canonical string used to distinguish the plugin type within the Smarter platform.
        The value is derived from the plugin manifest constant and is used for registration, serialization, and
        manifest validation.

        The kind is typically referenced in plugin manifests and API payloads to ensure the correct plugin logic
        is invoked for SQL-based plugins.

        :returns: The string identifier representing the plugin kind.
        :rtype: str

        :example:

            >>> plugin = SqlPlugin()
            >>> plugin.kind
            'sql'
        """
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMSqlPlugin]:
        """
        Retrieve the manifest for this plugin as a Pydantic model.

        This property returns the plugin's manifest, which contains the configuration and specification
        for the SQL plugin in the form of a validated Pydantic model. If the manifest is not already set
        and the plugin is ready, it will be constructed from the current plugin data using the appropriate
        Pydantic model class.

        The manifest is essential for validating plugin configuration, generating OpenAI-compatible schemas,
        and ensuring the plugin operates with the correct parameters and metadata.

        :returns: The manifest as a ``SAMSqlPlugin`` Pydantic model instance, or ``None`` if unavailable.
        :rtype: Optional[SAMSqlPlugin]

        .. note::

            If the manifest is not present but the plugin is ready, this property will attempt to reconstruct
            the manifest from the plugin's JSON representation.

        :example:

            >>> plugin = SqlPlugin()
            >>> manifest = plugin.manifest
            >>> print(manifest.spec.sqlData.sql_query)
            SELECT * FROM auth_user WHERE username = '{username}';
        """
        if not self._manifest and self.ready:
            # if we don't have a manifest but we do have Django ORM data then
            # we can work backwards to the Pydantic model
            manifest_json = self.to_json()
            if manifest_json is not None:
                self._manifest = SAMSqlPlugin(**manifest_json)  # type: ignore[call-arg]
        return self._manifest

    @property
    def plugin_data(self) -> Optional[PluginDataSql]:
        """
        Return the plugin data as a Django ORM instance.

        This property provides access to the plugin's data in the form of a Django ORM model instance.
        It handles multiple scenarios for retrieving or constructing the plugin data:

        - If the plugin data has already been set, it is returned directly.
        - If both a manifest and plugin metadata are present, the plugin data is constructed from the manifest and metadata.
        - If only plugin metadata is present, the plugin data is retrieved from the database using the metadata.
        - If neither is available, the property returns ``None``.

        This logic ensures that the plugin data is always consistent with the current manifest and database state,
        supporting both creation and update workflows.

        :returns: The plugin data as a ``PluginDataSql`` Django ORM instance, or ``None`` if unavailable.
        :rtype: Optional[PluginDataSql]

        :raises PluginDataSql.DoesNotExist: If the plugin metadata is present but no corresponding database entry exists.

        .. note::

            This property does not create new database entries; it only retrieves or constructs plugin data
            based on existing manifest and metadata.

        :example:

            >>> plugin = SqlPlugin()
            >>> data = plugin.plugin_data
            >>> print(data.sql_query)
            SELECT * FROM auth_user WHERE username = '{username}';
        """
        if self._plugin_data:
            return self._plugin_data

        try:
            self._plugin_data = PluginDataSql.get_cached_object(plugin=self.plugin_meta)  # type: ignore[call-arg]
            logger.debug(
                "retrieved existing PluginDataSql from database.",
            )
            return self._plugin_data
        except PluginDataSql.DoesNotExist:
            logger.debug(
                "no existing PluginDataSql found in database for plugin_meta: %s",
                self.plugin_meta,
            )

        # we only want a preexisting manifest ostensibly sourced
        # from the cli, not a lazy-loaded
        if self._manifest and self.plugin_meta:
            # this is an update scenario. the Plugin exists in the database,
            # AND we've received manifest data from the cli.
            plugin_data_django_model = self.plugin_data_django_model
            if plugin_data_django_model is None:
                raise SmarterPluginError(f"{self.formatted_class_name}.plugin_data() the manifest has no plugin data.")
            self._plugin_data = PluginDataSql(**plugin_data_django_model)
            self._plugin_data.save()
            logger.debug(
                "created new instance of %s from manifest and plugin metadata.",
                self.plugin_data_class.__name__,
            )
        if self.plugin_meta:
            # we don't have a Pydantic model but we do have an existing
            # Django ORM model instance, so we can use that directly.
            logger.debug(
                "retrieving PluginDataSql from database using plugin metadata.",
            )
            self._plugin_data = PluginDataSql.get_cached_data_by_plugin(
                plugin=self.plugin_meta,
            )
        # new Plugin scenario. there's nothing in the database yet.
        return self._plugin_data

    @property
    def plugin_data_class(self) -> Type[PluginDataSql]:
        """
        Return the Django ORM model class used for plugin data.

        This property provides the class reference for the Django model that stores
        SQL plugin data in the Smarter platform. It is useful for type checking,
        serialization, and for constructing new instances of plugin data objects.

        The returned class can be used to create, query, or update plugin data
        records in the database. This is especially relevant when integrating
        with Django's ORM or when performing migrations and schema validation.

        :returns: The Django ORM model class for SQL plugin data.
        :rtype: Type[PluginDataSql]

        :example:

            >>> plugin = SqlPlugin()
            >>> model_cls = plugin.plugin_data_class
            >>> isinstance(model_cls(), PluginDataSql)
            True
        """
        return PluginDataSql

    @property
    def plugin_data_serializer(self) -> PluginSqlSerializer:
        """
        Return the serializer instance for plugin data.

        This property provides a serializer object for the SQL plugin's data, allowing
        conversion between Django ORM model instances and JSON-compatible representations.
        The serializer is used for validating, serializing, and deserializing plugin data,
        especially when preparing data for API responses or manifest generation.

        If the serializer has not yet been instantiated, it will be created using the
        current plugin data. This ensures that the serializer always reflects the latest
        state of the plugin's data.

        :returns: An instance of ``PluginSqlSerializer`` for the plugin data.
        :rtype: PluginSqlSerializer

        :example:

            >>> plugin = SqlPlugin()
            >>> serializer = plugin.plugin_data_serializer
            >>> print(serializer.data)
            {'sql_query': "SELECT * FROM auth_user WHERE username = '{username}';", ...}
        """
        if not self._plugin_data_serializer:
            self._plugin_data_serializer = PluginSqlSerializer(self.plugin_data)
        return self._plugin_data_serializer

    @property
    def plugin_data_serializer_class(self) -> Type[PluginSqlSerializer]:
        """
        Return the serializer class used for SQL plugin data.

        This property provides the class reference for the serializer that is responsible
        for converting SQL plugin data between Django ORM model instances and JSON-compatible
        representations. The serializer class is essential for validation, serialization,
        and deserialization of plugin data, especially when integrating with APIs or
        generating manifests.

        Use this property when you need to instantiate a new serializer for SQL plugin data,
        perform type checks, or access serializer-specific methods and attributes.

        :returns: The serializer class for SQL plugin data.
        :rtype: Type[PluginSqlSerializer]

        :example:

            >>> plugin = SqlPlugin()
            >>> serializer_cls = plugin.plugin_data_serializer_class
            >>> serializer = serializer_cls(plugin.plugin_data)
            >>> isinstance(serializer, PluginSqlSerializer)
            True
        """
        return PluginSqlSerializer

    @property
    def plugin_data_django_model(self) -> Optional[SmarterDictType]:
        """
        Transform the Pydantic model to the PluginDataSql Django ORM model and return the plugin data definition as a JSON object.

        See the OpenAI documentation:
        https://platform.openai.com/docs/guides/function-calling?api-mode=prompt

        The Pydantic 'Parameters' model is not directly compatible with OpenAI's function calling schema,
        and our Django ORM model expects a dictionary format for the parameters. This method converts
        the Pydantic model to a dictionary suitable for creating a Django ORM model instance.

        :raises SmarterSqlPluginError: If the plugin manifest or SQL data is missing or invalid.
        :raises SmarterConfigurationError: If the parameters are not in the expected format.
        :returns: A dictionary representing the PluginDataSql Django ORM model.
        :rtype: Optional[SmarterDictType]

        **Example of a correctly formatted dictionary:**

        .. code-block:: python

            {
                "properties": {
                    "location": {
                        "type": "string",
                        "description": "The city and state, e.g., San Francisco, CA"
                    },
                    "unit": {
                        "type": "string",
                        "enum": ["Celsius", "Fahrenheit"],
                        "description": "The temperature unit to use. Infer this from the user's location."
                    }
                },
                "required": ["location", "unit"]
            }

        **Example of a Pydantic model:**

        .. code-block:: python

            [
                {
                    "name": "max_cost",
                    "type": "float",
                    "description": "the maximum cost that a student is willing to pay for a course.",
                    "required": False,
                    "enum": None,
                    "default": None
                },
                {
                    "name": "description",
                    "type": "string",
                    "description": "areas of specialization for courses in the catalogue.",
                    "required": False,
                    "enum": ["AI", "mobile", "web", "database", "network", "neural networks"],
                    "default": None
                }
            ]

        .. code-block:: yaml

            spec:
                selector:
                    directive: search_terms
                    searchTerms:
                    - admin
                    - Smarter platform
                    - admin account
                prompt:
                    provider: openai
                    systemRole: >
                    You are a helpful assistant for Smarter platform. You can provide information about the admin account of the Smarter platform.
                    model: gpt-6-luna
                    temperature: 0.0
                    maxTokens: 256
                connection: test_sql_connection
                sqlData:
                    sqlQuery: >
                    SELECT * FROM auth_user WHERE username = '{username}';
                    parameters:
                    - name: username
                        type: string
                        description: The username to query.
                        required: true
                        default: admin
                    - name: unit
                        type: string
                        enum:
                        - Celsius
                        - Fahrenheit
                        description: The temperature unit to use.
                        required: false
                        default: Celsius
                    testValues:
                    - name: username
                        value: admin
                    - name: unit
                        value: Celsius
                    limit: 10
        """
        if not self._manifest:
            return None

        if not isinstance(self.plugin_meta, PluginMeta):
            logger.debug(
                "plugin_meta is not set. plugin_meta: %s",
                self.plugin_meta,
            )

        if not isinstance(self.manifest, SAMSqlPlugin):
            raise SmarterSqlPluginError(
                f"{self.formatted_class_name}.plugin_data_django_model() error: {self.name} plugin manifest is not available."
            )

        sql_data = self.manifest.spec.sqlData.model_dump() if self.manifest else None
        if not sql_data:
            raise SmarterSqlPluginError(
                f"{self.formatted_class_name}.plugin_data_django_model() error: {self.name} missing required SQL data."
            )
        sql_data = {to_snake_case(key): value for key, value in sql_data.items()}

        connection_name = self._manifest.spec.connection if self._manifest else None
        if connection_name:
            # recast the Pydantic model to the PluginDataSql Django ORM model
            sql_data["connection"] = self._authorized_connection(connection_name)

        # recast the Pydantic model's parameters field
        # to conform to openai's function calling schema.
        recasted_parameters: SmarterDictType = {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        }
        parameters = self.manifest.spec.sqlData.parameters if self.manifest and self.manifest.spec else None
        if parameters and not isinstance(parameters, list):
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}.plugin_data_django_model() error: {self.name} parameters must be a list of dictionaries. Received: {parameters} {type(parameters)}"
            )
        if parameters:
            logger.debug("recasting parameters")
            for parameter in parameters:
                self._recast_parameter(parameter, recasted_parameters)

            sql_data["parameters"] = recasted_parameters

        description = self._plugin_data_description()
        return {
            "plugin": self.plugin_meta,
            "description": description,
            **sql_data,
        }  # type: ignore[call-arg]

    def _authorized_connection(self, connection_name: str) -> SqlConnection:
        """
        Return the plugin's SqlConnection, authorized for use, for :attr:`plugin_data_django_model`.

        It is the nearest that the plugin's owner may read: their own, their account's, or that of an
        account that shares with theirs, e.g. their organization's IT department.

        :param connection_name: The connection's name, from the manifest's ``spec.connection``.
        :returns: The SqlConnection.
        :raises SAMBrokerNotFoundError: If there is no such connection that the owner may read.
        """
        plugin_data_sqlconnection: Optional[SqlConnection] = None
        if self.user_profile:
            plugin_data_sqlconnection = resolve_by_name_or_none(
                SqlConnection.objects, connection_name, self.user_profile  # type: ignore[arg-type]
            )
        if not plugin_data_sqlconnection:
            # the manifest's mistake, not a bug: the cli answers it with 404 (#1187).
            raise SAMBrokerNotFoundError(
                message=f"spec.connection: {SqlConnection.__name__} {connection_name} not found in your account, or not shared with it",
                thing=MANIFEST_KIND,
                command=SmarterJournalCliCommands.APPLY,
            )

        plugin_data_sqlconnection.authorize()
        return plugin_data_sqlconnection

    def _recast_parameter(self, parameter: Parameter, recasted_parameters: SmarterDictType) -> None:
        """
        Add a manifest's parameter to the parameters of OpenAI's function calling schema.

        :param parameter: The parameter, from the manifest.
        :param recasted_parameters: The parameters in OpenAI's function calling schema, which this
            changes: the parameter is added to its ``properties``, and its name to ``required``
            if the parameter is required.
        :returns: None
        :raises SmarterConfigurationError: If the parameter is not a Parameter model, has no name or
            type, or its ``enum`` is not a list.
        """
        if not isinstance(parameter, Parameter):
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}.plugin_data_django_model() error: {self.name} each parameter must be a Pydantic Parameter model. Received: {parameter} {type(parameter)}"
            )
        # if the parameter is a Pydantic model, we need to convert it to a
        # standard json dict.
        parameter_json = parameter.model_dump()
        logger.debug(
            "processing parameter: %s",
            parameter_json,
        )
        if not isinstance(parameter_json, dict):
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}.plugin_data_django_model() error: {self.name} each parameter must be a valid json dict. Received: {parameter_json} {type(parameter_json)}"
            )
        if "name" not in parameter_json or "type" not in parameter_json:
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}.plugin_data_django_model() error: {self.name} each parameter must have a 'name' and 'type' field. Received: {parameter_json}"
            )
        recasted_parameters["properties"][parameter_json["name"]] = {
            "type": parameter_json["type"],
            "description": parameter_json.get("description", ""),
        }
        if "enum" in parameter_json and parameter_json["enum"]:
            if not isinstance(parameter_json["enum"], list):
                raise SmarterConfigurationError(
                    f"{self.formatted_class_name}.plugin_data_django_model() error: {self.name} parameter 'enum' must be a list. Received: {parameter_json['enum']} {type(parameter_json['enum'])}"
                )
            recasted_parameters["properties"][parameter_json["name"]]["enum"] = parameter_json["enum"]
        if parameter_json.get("required", False):
            recasted_parameters["required"].append(parameter_json["name"])
        if "default" in parameter_json and parameter_json["default"] is not None:
            recasted_parameters["properties"][parameter_json["name"]]["default"] = parameter_json["default"]

    def _plugin_data_description(self) -> Optional[str]:
        """
        Return the description of the plugin's data, for :attr:`plugin_data_django_model`.

        :returns: The manifest's description, else the PluginMeta's, else ``no description``.
        """
        if self.manifest and self.manifest.metadata:
            description = self.manifest.metadata.description
        elif self.plugin_meta:
            description = self.plugin_meta.description
        else:
            description = "no description"
        return description

    @classmethod
    def example_manifest(cls, kwargs: Optional[SmarterDictType] = None) -> SmarterDictType:
        """
        Use Pydantic models to generate an example manifest for SqlPlugin.

        This class method creates a sample manifest dictionary for the SqlPlugin,
        illustrating the required structure and fields. The example manifest includes
        metadata, specification, and SQL query details, demonstrating how to configure
        the plugin for use within the Smarter platform.

        :param kwargs: Optional dictionary of additional fields to include in the manifest.
        :returns: A dictionary representing the example manifest for the SqlPlugin.
        :rtype: dict

        See Also:

        - :py:class:`smarter.lib.manifest.enum.SAMKeys`
        - :py:class:`smarter.lib.manifest.enum.SAMMetadataKeys`
        - :py:class:`smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.model.SAMSqlPlugin`
        - :py:class:`smarter.apps.backoffice.llmtool.manifest.models.common.plugin.enum.SAMPluginClasses`
        - :py:class:`smarter.apps.backoffice.llmtool.manifest.models.common.plugin.enum.SAMPluginCommonSpecSelectorKeyDirectiveValues`
        - :py:class:`smarter.apps.backoffice.llmtool.manifest.models.common.plugin.enum.SAMPluginCommonSpecPromptKeys`
        """
        # build out the sub-models first
        metadata = SAMPluginCommonMetadata(
            name="sql_example",
            pluginClass=SAMPluginClasses.SQL.value,
            description="Get additional information about courses available at Stackademy.",
            version="0.1.0",
            tags=["db", "sql", "database"],
            annotations={
                "smarter.sh/created_by": "smarter_sql_plugin_broker",
                "smarter.sh/plugin": "sql_example",
            },
        )
        selector = SAMPluginCommonSpecSelector(
            directive=SAMPluginCommonSpecSelectorKeyDirectiveValues.SEARCHTERMS.value,
            searchTerms=[
                "smarter",
                "users",
                smarter_settings.platform_admin_username,
            ],
        )
        prompt = SAMPluginCommonSpecPrompt(
            provider=smarter_settings.llm_default_provider,
            systemRole="You are a helpful sales agent for Stackademy. You can provide information about courses available at Stackademy.\n",
            model=smarter_settings.llm_default_model,
            temperature=smarter_settings.llm_default_temperature,
            maxTokens=smarter_settings.llm_default_max_tokens,
        )
        connection = "example_connection"
        sql_data = SqlData(
            sqlQuery="SELECT c.course_code, c.course_name, c.description, c.cost, prerequisite.course_code AS prerequisite_course_code, prerequisite.course_name AS prerequisite_course_name FROM courses c LEFT JOIN courses prerequisite ON c.prerequisite_id = prerequisite.course_id WHERE ((c.description LIKE CONCAT('%', {description}, '%')) OR ({description} IS NULL)) AND (c.cost <= {max_cost} OR {max_cost} IS NULL) ORDER BY c.prerequisite_id;\n",
            parameters=[
                Parameter(
                    name="max_cost",
                    type=ParameterType.NUMBER,
                    description="the maximum cost that a student is willing to pay for a course.",
                    required=False,
                    enum=None,
                    default=None,
                ),
                Parameter(
                    name="description",
                    type=ParameterType.STRING,
                    description="areas of specialization for courses in the catalogue.",
                    required=False,
                    enum=["AI", "mobile", "web", "database", "network", "neural networks"],
                    default=None,
                ),
            ],
            testValues=[
                TestValue(
                    name="description",
                    value="AI",
                ),
                TestValue(
                    name="max_cost",
                    value="500",
                ),
            ],
            limit=10,
        )

        spec = SAMSqlPluginSpec(
            selector=selector,
            prompt=prompt,
            connection=connection,
            sqlData=sql_data,
        )
        status = SAMPluginCommonStatus(
            accountNumber="0123456789",
            username=smarter_settings.platform_admin_username,
            recordLocator="example_record_locator",
            created=datetime(2024, 1, 1, 0, 0, 0),
            modified=datetime(2024, 1, 1, 0, 0, 0),
        )

        # build the full Pydantic model from the sub-models
        sam_sql_plugin = SAMSqlPlugin(
            apiVersion=SmarterApiVersions.V1,
            kind=MANIFEST_KIND,
            metadata=metadata,
            spec=spec,
            status=status,
        )

        return json.loads(sam_sql_plugin.model_dump_json())

    @property
    def uses_end_user(self) -> bool:
        """Whether the query contains ``{smarter_user_id}``.

        See :mod:`smarter.apps.backoffice.llmtool.end_user`.
        """
        if not self.plugin_data:
            return False
        return mentions_user_id(self.plugin_data.sql_query)

    def create(self):
        """
        Create the plugin in the database.

        This method handles the creation of the SQL plugin in the database by invoking
        the superclass's create method. It ensures that all necessary data is properly
        initialized and stored according to the plugin's configuration.

        .. note::

            This method currently does not implement any additional logic beyond calling
            the superclass's create method.

        :returns: None
        :rtype: None
        """
        logger.debug("called.")
        super().create()

    # pylint: disable=too-many-branches,too-many-statements
    def tool_call_fetch_plugin_response(
        self, function_args: Union[SmarterDictType, list, str, None]
    ) -> Optional[Union[SmarterDictType, list, str]]:
        """
        Fetch information from a Plugin object in response to an OpenAI API tool call.

        This method processes the arguments received from an OpenAI function call,
        interpolates them into the SQL query, executes the query, and returns the result.

        See the OpenAI documentation:
        https://platform.openai.com/docs/assistants/tools/function-calling/quickstart

        **Example tool call payload:**

        .. code-block:: python

            "tool_calls": [
                {
                    "id": "call_1Ucn2R5WmBh7TtoE197SsP3p",
                    "function": {
                        "arguments": "{\"description\":\"AI\"}",  # these are the function_args
                        "name": "smarter_plugin_0000004468"
                    },
                    "type": "function"
                }
            ]

        :param function_args: Arguments for the function call, as a dict, list, or JSON string.
        :return: The result of the SQL query as a string, or an empty string if no results.
        :raises SmarterSqlPluginError: If plugin data or SQL connection is invalid, or arguments are malformed.

        Sends the SqlPlugin request lifecycle signals, from ``sql_plugin_request_started`` to
        ``sql_plugin_request_completed``. See :py:mod:`smarter.apps.backoffice.llmtool.plugin.request`.
        """
        with PluginRequest(
            SQL_PLUGIN_REQUEST_SIGNALS, sender=self.__class__, plugin=self, function_args=function_args
        ) as plugin_request:
            logger.debug("called.")

            if not self.plugin_data:
                raise SmarterSqlPluginError(
                    f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} plugin data is not available."
                )
            sql_connection = self.plugin_data.connection
            if not isinstance(sql_connection, SqlConnection):
                raise SmarterSqlPluginError(
                    f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} plugin data SqlConnection is not a valid SqlConnection instance."
                )

            # combine the arguments into a single dictionary
            params = self._merged_function_args(function_args)

            # example sql query:
            # SELECT c.course_code, c.course_name, c.description, prerequisite.course_code AS prerequisite_course_code
            # FROM courses c
            #      LEFT JOIN courses prerequisite ON c.prerequisite_id = prerequisite.course_id
            # WHERE ((description LIKE '%' || {description}) OR ({description} IS NULL))
            #   AND (c.cost <= {max_cost} OR {max_cost} IS NULL)
            # ORDER BY c.prerequisite_id;
            sql = self.plugin_data.sql_query
            if not isinstance(sql, str):
                raise SmarterSqlPluginError(
                    f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} sql_query must be a string."
                )

            # function_args example: [{"description":"AI"}]
            # iterate the list and replace the placeholders in the SQL query
            # for arg in function_args:
            #     if not isinstance(arg, dict):
            #         raise SmarterSqlPluginError(
            #             f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} function_args must be a list of dictionaries."
            #         )
            #     for key, value in arg.items():
            #         if not isinstance(key, str):
            #             raise SmarterSqlPluginError(
            #                 f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} function_args keys must be strings."
            #             )
            #         sql = sql.replace(f"{{{key}}}", str(value))

            # normalize the query template *before* interpolating the arguments, so that
            # the normalization cannot alter the arguments, nor their escaping.
            sql = self._normalized_sql_template(sql)
            user = self.required_end_user()
            user_id = user.user_id if user else None
            backslash_escapes = "mysql" in str(sql_connection.db_engine).lower()
            # what the database runs, and the same query without the user's id, for the logs and the cache key.
            executable_sql = interpolate(sql, params, user_id, backslash_escapes)
            sql = interpolate(sql, params, None, backslash_escapes)

            logger.debug(
                "executing remote SQL query: %s",
                sql,
            )

            limit = (
                self.plugin_data.limit
                if self.plugin_data.limit and self.plugin_data.limit < MAX_SQL_QUERY_LENGTH
                else MAX_SQL_QUERY_LENGTH
            )

            # the cache key must include everything that can alter the result,
            # including the connection, since identical sql can run against different databases, and
            # the user whose id the query contains.
            # whether the result came from the database, rather than from the cache.
            executed: list[bool] = []

            @cache_results(timeout=PluginCacheTtl.SQL)
            def get_cached_query_result(connection_id: int, sql: str, limit: int, user_key: str) -> Union[str, bool]:
                executed.append(True)
                sql_connection.connected = None
                retval = sql_connection.execute_query(sql=executable_sql, limit=limit)
                self._signal_authentication(plugin_request, sql_connection)
                if retval is False:
                    # execute_query() returns False when the query fails. raise rather than
                    # return so that failed queries are never cached. any other unexpected
                    # type is returned, and rejected below, so that it isn't mistaken for a
                    # failed query.
                    raise SmarterSqlPluginError(
                        f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} SQL query failed: {sql}"
                    )
                logger.debug(
                    "fetched and cached SQL query result for query: %s",
                    sql,
                )
                return retval

            try:
                user_key = user.key if user else ""
                retval = get_cached_query_result(sql_connection.pk, sql, limit, user_key)
            except SmarterSqlPluginError as e:
                logger.warning("%s. Returning empty string.", e)
                plugin_request.failed(error=str(e))
                return ""

            response = self._sql_response(plugin_request, retval, executed, sql)
            return response

    def _merged_function_args(self, function_args: Union[SmarterDictType, list, str, None]) -> SmarterDictType:
        """
        Combine a tool call's arguments into a single dictionary, for :meth:`tool_call_fetch_plugin_response`.

        :param function_args: The arguments, as a dict, a list of dicts, or a JSON string of either.
        :returns: The arguments, by name.
        :raises SmarterSqlPluginError: If the arguments are not valid JSON, nor a dict or a list of dicts.
        """
        function_args = function_args or []
        if isinstance(function_args, str):
            try:
                function_args = json.loads(function_args)
            except json.JSONDecodeError as e:
                raise SmarterSqlPluginError(
                    f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} function_args is not a valid JSON string. Error: {e}"
                ) from e
        if isinstance(function_args, dict):
            function_args = [function_args]

        if not isinstance(function_args, list):
            raise SmarterSqlPluginError(
                f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} function_args must be a dict or a JSON string."
            )

        params: SmarterDictType = {}
        for d in function_args:
            if not isinstance(d, dict):
                raise SmarterSqlPluginError(
                    f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} function_args must be a list of dictionaries."
                )
            params.update(d)
        return params

    @staticmethod
    def _normalized_sql_template(sql: str) -> str:
        """
        Return the plugin's query template on one line, ending in a semicolon.

        :param sql: The query template, with ``{placeholder}`` for each argument.
        :returns: The template, stripped, with its newlines replaced by spaces, its backslash escapes
            removed, and a ``;`` at the end.
        """
        sql = sql.strip()
        sql = sql.replace("\n", " ")
        # the regular expression \\. matches a backslash and the character after it, e.g. \n
        # in the template's text, and re.sub() removes each such pair.
        sql = re.sub(r"\\.", "", sql)
        if not sql.endswith(";"):
            sql += ";"
        return sql

    @staticmethod
    def _signal_authentication(plugin_request: PluginRequest, sql_connection: SqlConnection) -> None:
        """
        Send the signal of whether the connection could connect to the database.

        :param plugin_request: The request's lifecycle, which sends the signals.
        :param sql_connection: The connection, whose ``connected`` is True, False, or None if it did not try.
        :returns: None
        """
        if sql_connection.connected is True:
            plugin_request.authenticated(connection=sql_connection.name)
        elif sql_connection.connected is False:
            plugin_request.authentication_failed(
                connection=sql_connection.name, error="could not connect to the database"
            )

    def _sql_response(
        self,
        plugin_request: PluginRequest,
        retval: Union[str, bool],
        executed: list[bool],
        sql: str,
    ) -> Union[SmarterDictType, list, str]:
        """
        Return the query's result to the LLM, and send the ``responded`` signal.

        :param plugin_request: The request's lifecycle, which sends the signal.
        :param retval: The query's result.
        :param executed: Holds ``True`` if the result came from the database, rather than from the cache.
        :param sql: The query, without the user's id.
        :returns: The result, or an empty string if it is empty.
        :raises SmarterSqlPluginError: If the result is not a str, list or dict.
        """
        if not retval:
            logger.warning(
                "SQL query returned no results. Returning empty string.",
            )
            plugin_request.responded(response="", cached=not executed, sql=sql)
            return ""
        if not isinstance(retval, (str, list, dict)):
            raise SmarterSqlPluginError(
                f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} SQL query returned an unexpected type: {type(retval)}. Expected str, list, or dict."
            )
        plugin_request.responded(response=retval, cached=not executed, sql=sql)
        return retval

    def to_json(self, version: str = "v1") -> Optional[SmarterDictType]:
        """
        Serialize the SqlPlugin instance to a JSON-compatible dictionary suitable for Pydantic import.

        This method transforms the plugin's internal state, including its manifest and data,
        into a dictionary format that can be used to instantiate a Pydantic model. This is
        primarily used for rendering a plugin manifest for the Smarter API, enabling
        interoperability between Django ORM models and Pydantic schemas.

        The output includes all relevant plugin fields, with the SQL data section populated
        from the plugin's serializer. This ensures that the manifest is complete and
        conforms to the expected schema for API consumption or further validation.

        :param version: The API version to use for serialization. Only "v1" is supported.
        :type version: str

        :returns: A dictionary representing the plugin in JSON format, or ``None`` if the plugin is not ready.
        :rtype: Optional[SmarterDictType]

        :raises SmarterPluginError: If the plugin is not ready, the data is not a valid JSON object, or an unsupported version is specified.

        :note:
            The returned dictionary is structured for compatibility with Pydantic models and
            the Smarter API manifest specification. The SQL data is injected from the plugin's
            serializer to ensure accurate representation.

        :example:

            >>> plugin = SqlPlugin()
            >>> manifest_json = plugin.to_json()
            >>> print(manifest_json["spec"]["sqlData"]["sql_query"])
            SELECT * FROM auth_user WHERE username = '{username}';
        """
        if self.ready:
            if version == "v1":
                retval = super().to_json(version=version)
                if not retval:
                    raise SmarterPluginError(
                        f"{self.formatted_class_name}.to_json() error: {self.name} plugin is not ready."
                    )
                if not isinstance(retval, dict):
                    raise SmarterPluginError(
                        f"{self.formatted_class_name}.to_json() error: {self.name} plugin data is not a valid JSON object. Received: {type(retval)}"
                    )
                retval[SAMKeys.SPEC.value][self.data_key] = (
                    self.plugin_data_serializer.data if self.plugin_data_serializer else None
                )
                # parameters are stored in OpenAI function calling schema. convert them back to manifest format.
                retval[SAMKeys.SPEC.value][self.data_key]["parameters"] = self.parameters_to_manifest(
                    self.plugin_data.parameters if self.plugin_data else None
                )
                # the connection is a top-level spec field in the manifest, not a field of the data section.
                retval[SAMKeys.SPEC.value]["connection"] = (
                    self.plugin_data.connection.name if self.plugin_data and self.plugin_data.connection else None
                )
                return json.loads(json.dumps(retval))
            raise SmarterPluginError(f"Invalid version: {version}")
        return None
