"""An SqlPlugin's manifest and database rows: its PluginDataSql, serializers, connection and parameters."""

from typing import Optional, Type

from smarter_types import SAMPluginClasses

from smarter.apps.backoffice.connection.models import SqlConnection
from smarter.apps.backoffice.llmtool.manifest.models.common import Parameter
from smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.model import (
    SAMSqlPlugin,
)
from smarter.apps.backoffice.llmtool.models import PluginDataSql, PluginMeta
from smarter.apps.backoffice.llmtool.plugin.base import PluginBase, SmarterPluginError
from smarter.apps.backoffice.llmtool.serializers import PluginSqlSerializer
from smarter.apps.core.account.hierarchy.sharing import resolve_by_name_or_none
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.common.exceptions import SmarterConfigurationError
from smarter.common.utils import to_snake_case
from smarter.lib import json, logging
from smarter.lib.manifest.broker.error_classes import SAMBrokerNotFoundError
from smarter.lib.manifest.enum import SAMKeys
from smarter.lib.typing import SmarterDictType

from .common import SmarterSqlPluginError, should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class SqlPluginRecords(PluginBase):
    """An SqlPlugin's manifest and database rows: its PluginDataSql, serializers, connection and parameters."""

    SAMPluginType = SAMSqlPlugin
    _manifest: Optional[SAMSqlPlugin] = None
    _metadata_class = SAMPluginClasses.SQL.value
    _plugin_data: PluginDataSql | None = None
    _plugin_data_serializer: PluginSqlSerializer | None = None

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
