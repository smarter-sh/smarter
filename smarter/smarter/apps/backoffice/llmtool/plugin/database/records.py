"""
A SqlPlugin's manifest and rows.

The manifest is a :class:`~smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.model.SAMSqlPlugin`, and the
plugin's data a :class:`~smarter.apps.backoffice.llmtool.models.PluginDataSql`.
"""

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
    """
    The part of a SqlPlugin that reads its manifest, and reads and writes its rows.

    It finds the SqlConnection that the manifest names, among those that the plugin's owner may read, and turns the
    manifest's parameters into the JSON Schema of OpenAI's function calling.
    """

    SAMPluginType = SAMSqlPlugin
    _manifest: Optional[SAMSqlPlugin] = None
    _metadata_class = SAMPluginClasses.SQL.value
    _plugin_data: PluginDataSql | None = None
    _plugin_data_serializer: PluginSqlSerializer | None = None

    @property
    def manifest(self) -> Optional[SAMSqlPlugin]:
        """
        Return the plugin's manifest, as its Pydantic model.

        A plugin that was loaded from the database builds it from its rows, with :meth:`to_json`, the first time.

        :returns: The manifest, or None for a plugin that has neither a manifest nor rows.

        .. code-block:: python

            plugin.manifest.spec.sqlData.sqlQuery
            # SELECT * FROM auth_user WHERE username = '{username}';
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
        Return the plugin's :class:`~smarter.apps.backoffice.llmtool.models.PluginDataSql`.

        It is read from the cache or the database. A plugin that has a manifest, but no such row, creates the row from
        the manifest, and saves it.

        :returns: The row, or None for a plugin that does not exist yet.
        :raises PluginDataSql.DoesNotExist: If the plugin exists, but has neither the row nor a manifest.

        .. code-block:: python

            plugin.plugin_data.sql_query
            # SELECT * FROM auth_user WHERE username = '{username}';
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
        Return the Django model of the plugin's data.

        :returns: ``PluginDataSql``.
        """
        return PluginDataSql

    @property
    def plugin_data_serializer(self) -> PluginSqlSerializer:
        """
        Return the serializer of the plugin's data, created on first use.

        Its ``data`` is the plugin's query in camelCase, for the manifest.

        :returns: The ``PluginSqlSerializer``.
        """
        if not self._plugin_data_serializer:
            self._plugin_data_serializer = PluginSqlSerializer(self.plugin_data)
        return self._plugin_data_serializer

    @property
    def plugin_data_serializer_class(self) -> Type[PluginSqlSerializer]:
        """
        Return the class of the serializer of the plugin's data.

        :returns: ``PluginSqlSerializer``.
        """
        return PluginSqlSerializer

    @property
    def plugin_data_django_model(self) -> Optional[SmarterDictType]:
        """
        Return the values of the plugin's ``PluginDataSql`` row, from its manifest.

        They are ``spec.sqlData`` of the manifest, with snake_case names, with these differences:

        - ``connection`` is the connection that the manifest names, rather than its name;
        - ``parameters`` is the JSON Schema of OpenAI's function calling, rather than a list, because it is sent to the
          LLM as it is stored.

        For example, this parameter of a manifest:

        .. code-block:: yaml

            parameters:
              - name: unit
                type: string
                enum: [Celsius, Fahrenheit]
                description: The temperature unit to use.
                required: true

        is stored as:

        .. code-block:: python

            {
                "type": "object",
                "properties": {
                    "unit": {
                        "type": "string",
                        "description": "The temperature unit to use.",
                        "enum": ["Celsius", "Fahrenheit"],
                    }
                },
                "required": ["unit"],
                "additionalProperties": False,
            }

        See https://platform.openai.com/docs/guides/function-calling.

        :returns: The values, or None if the plugin has no manifest.
        :raises SmarterSqlPluginError: If the manifest has no query.
        :raises SAMBrokerNotFoundError: If it names a SqlConnection that the plugin's owner may not read.
        :raises SmarterConfigurationError: If a parameter is not valid.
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
        Create the plugin in the database, from its manifest.

        See :meth:`~smarter.apps.backoffice.llmtool.plugin.base.lifecycle.PluginLifecycle.create`.
        """
        logger.debug("called.")
        super().create()

    def to_json(self, version: str = "v1") -> Optional[SmarterDictType]:
        """
        Return the plugin's manifest, as JSON-compatible data, built from its rows.

        The parameters are turned back into the manifest's list, with :meth:`parameters_to_manifest`.

        :param version: The manifest's api version. Only ``v1`` is supported.
        :returns: The manifest, or None if the plugin is not ready.
        :raises SmarterPluginError: If the version is not supported.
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
