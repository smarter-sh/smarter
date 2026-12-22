"""
A Plugin that uses a remote REST API server to retrieve its return data.

.. note::

    This is a complex AI resource that exists within the following class hierarchy

    1. Smarter Secret: The authentication credential for the remote API connection.
    2. Smarter API Connection: The complete connection configuration to the remote REST API server (base url, authentication method, api key, timeout, proxy, etc.).
    3. Smarter API Plugin: The plugin that defines the API endpoint, HTTP method, headers, body and parameters to send to the remote REST API server. It declares at least one parameter, a value that the LLM passes to the API.
    4. Smarter LLMClient: The prompting resource (LLMClient, Agent, Workflow unit, etcetera) that includes the API Plugin.

The Stackademy example project's API Plugin is built from these four resources. Their manifests are in
the `smarter-sh/stackademy <https://github.com/smarter-sh/stackademy>`__ repository:

- `data/manifests/website/secrets/stackademy-catalog-api-key.yaml <https://github.com/smarter-sh/stackademy/blob/main/data/manifests/website/secrets/stackademy-catalog-api-key.yaml>`__
- `data/manifests/website/connections/api/stackademy-catalog-api.yaml.tpl <https://github.com/smarter-sh/stackademy/blob/main/data/manifests/website/connections/api/stackademy-catalog-api.yaml.tpl>`__
- `data/manifests/website/plugins/api/stackademy-api.yaml <https://github.com/smarter-sh/stackademy/blob/main/data/manifests/website/plugins/api/stackademy-api.yaml>`__
- `data/manifests/website/llm-clients/stackademy-api.yaml <https://github.com/smarter-sh/stackademy/blob/main/data/manifests/website/llm-clients/stackademy-api.yaml>`__
"""

import re
from dataclasses import dataclass
from datetime import datetime
from http import HTTPStatus
from typing import Any, Optional, Type, Union
from urllib.parse import quote

from cache_results import cache_results
from smarter_types import SAMPluginClasses

from smarter.apps.backoffice.connection.models import ApiConnection
from smarter.apps.backoffice.llmtool.const import PluginCacheTtl
from smarter.apps.backoffice.llmtool.end_user import (
    USER_ID_PARAMETER,
    USER_ID_PLACEHOLDER,
    header_value,
    mentions_user_id,
    path_segment,
    with_user_id,
)
from smarter.apps.backoffice.llmtool.manifest.enum import (
    SAMPluginCommonSpecSelectorKeyDirectiveValues,
)
from smarter.apps.backoffice.llmtool.manifest.models.api_plugin.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.llmtool.manifest.models.api_plugin.model import (
    SAMApiPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.api_plugin.spec import (
    ApiData,
    SAMApiPluginSpec,
)
from smarter.apps.backoffice.llmtool.manifest.models.common import (
    Parameter,
    ParameterType,
    RequestHeader,
    TestValue,
    UrlParam,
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
from smarter.apps.backoffice.llmtool.models import PluginDataApi, PluginMeta
from smarter.apps.backoffice.llmtool.serializers import PluginApiSerializer
from smarter.apps.core.account.utils.hierarchy import resolve_by_name_or_none
from smarter.common.api import SmarterApiVersions
from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterHttpMethods
from smarter.common.exceptions import SmarterConfigurationError
from smarter.common.utils import to_snake_case
from smarter.lib import json, logging
from smarter.lib.django import waffle
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.manifest.enum import SAMKeys
from smarter.lib.typing import SmarterDictType, required

from .base import PluginBase, SmarterPluginError
from .request import API_PLUGIN_REQUEST_SIGNALS, PluginRequest


# pylint: disable=W0613
def should_log(level):
    """Check if logging should be done based on the waffle switch."""
    return waffle.switch_is_active(SmarterWaffleSwitches.PLUGIN_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)
MAX_API_RESULTS = 1000  # Maximum number of API response rows to return, to prevent excessive load on the remote API


class SmarterApiPluginError(SmarterPluginError):
    """Base class for all API plugin errors."""


@dataclass(frozen=True)
class ApiPluginRequest:
    """
    An ApiPlugin's request: its manifest, with the LLM's arguments in their places.

    See :meth:`ApiPlugin.resolved_request`.
    """

    method: str
    endpoint: str
    url_params: SmarterDictType
    headers: dict[str, str]
    body: Optional[Union[SmarterDictType, list[Any]]]


def merge_arguments(static: SmarterDictType, arguments: SmarterDictType) -> SmarterDictType:
    """
    Add the LLM's arguments to the static values of a manifest's ``urlParams`` or ``body``.

    :param static: The static values. The arguments replace those of the same name, except one that contains
        ``{smarter_user_id}``, so that nobody can talk the LLM into asking for another user's data.
    :param arguments: The LLM's arguments.
    :returns: A new dict.
    """
    merged = dict(static)
    for name, value in arguments.items():
        if mentions_user_id(static.get(name)):
            logger.warning("the LLM's argument %s was dropped: its value is the signed-in user's id", name)
            continue
        merged[name] = value
    return merged


class ApiPlugin(PluginBase):
    """
    Implements a plugin that sends HTTP requests to a remote REST API server to retrieve data.

    This class provides the logic for integrating REST API-based plugins into the Smarter platform. It supports
    manifest-driven configuration, parameter validation, and authenticated request execution. The plugin can be
    instantiated from either a manifest (Pydantic model) or an existing Django ORM instance.

    Key Features:

        - Accepts plugin configuration via manifest or ORM model.
        - Validates and recasts parameter definitions to conform to OpenAI function calling schema.
        - Interpolates user-provided arguments into ``{placeholder}`` path segments of the endpoint, with URL encoding.
        - Sends remaining arguments as URL query string parameters (``GET``, ``DELETE``) or as JSON body fields (``POST``, ``PUT``, ``PATCH``).
        - Executes requests using a remote API connection, which supplies the base url, authentication and timeout.
        - Handles errors related to configuration, connection, and request execution.
        - Provides example manifest generation for testing and documentation.

    Usage:

        - Instantiate with a manifest or ORM model.
        - Use `tool_call_fetch_plugin_response()` to execute API requests with arguments from OpenAI tool calls.
        - Use `plugin_data_django_model` to convert manifest data to a Django ORM-compatible dictionary.
        - Use `example_manifest()` to generate a sample manifest for this plugin type.

    .. note::

        - Static ``urlParams``, ``headers`` and ``body`` from the manifest are sent with every request. Arguments
          from the LLM tool call take precedence over static values of the same name.
        - The maximum number of returned rows is limited to prevent excessive load on the remote API.
        - Only ``GET`` responses are cached. Failed requests are never cached.
        - Logging is controlled via feature switches and log level settings.

    .. seealso::

        - OpenAI Function Calling: https://platform.openai.com/docs/guides/function-calling?api-mode=prompt
        - Smarter Plugin Manifest Documentation
    """

    SAMPluginType = SAMApiPlugin

    _manifest: Optional[SAMApiPlugin] = None
    _metadata_class = SAMPluginClasses.API.value
    _plugin_data: PluginDataApi | None = None
    _plugin_data_serializer: PluginApiSerializer | None = None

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
        is invoked for API-based plugins.

        :returns: The string identifier representing the plugin kind.
        :rtype: str

        :example:

            >>> plugin = ApiPlugin()
            >>> plugin.kind
            'api'
        """
        return MANIFEST_KIND

    @property
    def manifest(self) -> Optional[SAMApiPlugin]:
        """
        Retrieve the manifest for this plugin as a Pydantic model.

        This property returns the plugin's manifest, which contains the configuration and specification
        for the API plugin in the form of a validated Pydantic model. If the manifest is not already set
        and the plugin is ready, it will be constructed from the current plugin data using the appropriate
        Pydantic model class.

        The manifest is essential for validating plugin configuration, generating OpenAI-compatible schemas,
        and ensuring the plugin operates with the correct parameters and metadata.

        :returns: The manifest as a ``SAMApiPlugin`` Pydantic model instance, or ``None`` if unavailable.
        :rtype: Optional[SAMApiPlugin]

        .. note::

            If the manifest is not present but the plugin is ready, this property will attempt to reconstruct
            the manifest from the plugin's JSON representation.

        :example:

            >>> plugin = ApiPlugin()
            >>> manifest = plugin.manifest
            >>> print(manifest.spec.apiData.endpoint)
            /api/v1/demos/stackademy/course-catalogue/
        """
        if not self._manifest and self.ready:
            # if we don't have a manifest but we do have Django ORM data then
            # we can work backwards to the Pydantic model
            manifest_json = self.to_json()
            if manifest_json is not None:
                self._manifest = SAMApiPlugin(**manifest_json)  # type: ignore[call-arg]
        return self._manifest

    @property
    def plugin_data(self) -> Optional[PluginDataApi]:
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

        :returns: The plugin data as a ``PluginDataApi`` Django ORM instance, or ``None`` if unavailable.
        :rtype: Optional[PluginDataApi]

        :raises PluginDataApi.DoesNotExist: If the plugin metadata is present but no corresponding database entry exists.

        .. note::

            This property does not create new database entries; it only retrieves or constructs plugin data
            based on existing manifest and metadata.

        :example:

            >>> plugin = ApiPlugin()
            >>> data = plugin.plugin_data
            >>> print(data.endpoint)
            /api/v1/demos/stackademy/course-catalogue/
        """
        if self._plugin_data:
            return self._plugin_data

        try:
            self._plugin_data = PluginDataApi.get_cached_object(plugin=self.plugin_meta)  # type: ignore[call-arg]
            logger.debug(
                "retrieved existing PluginDataApi from database.",
            )
            return self._plugin_data
        except PluginDataApi.DoesNotExist:
            logger.debug(
                "no existing PluginDataApi found in database for plugin_meta: %s",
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
            self._plugin_data = PluginDataApi(**plugin_data_django_model)
            self._plugin_data.save()
            logger.debug(
                "created new instance of %s from manifest and plugin metadata.",
                self.plugin_data_class.__name__,
            )
        if self.plugin_meta:
            # we don't have a Pydantic model but we do have an existing
            # Django ORM model instance, so we can use that directly.
            logger.debug(
                "retrieving PluginDataApi from database using plugin metadata.",
            )
            self._plugin_data = PluginDataApi.get_cached_data_by_plugin(
                plugin=self.plugin_meta,
            )
        # new Plugin scenario. there's nothing in the database yet.
        return self._plugin_data

    @property
    def plugin_data_class(self) -> Type[PluginDataApi]:
        """
        Return the Django ORM model class used for plugin data.

        This property provides the class reference for the Django model that stores
        API plugin data in the Smarter platform. It is useful for type checking,
        serialization, and for constructing new instances of plugin data objects.

        The returned class can be used to create, query, or update plugin data
        records in the database. This is especially relevant when integrating
        with Django's ORM or when performing migrations and schema validation.

        :returns: The Django ORM model class for API plugin data.
        :rtype: Type[PluginDataApi]

        :example:

            >>> plugin = ApiPlugin()
            >>> model_cls = plugin.plugin_data_class
            >>> isinstance(model_cls(), PluginDataApi)
            True
        """
        return PluginDataApi

    @property
    def plugin_data_serializer(self) -> PluginApiSerializer:
        """
        Return the serializer instance for plugin data.

        This property provides a serializer object for the API plugin's data, allowing
        conversion between Django ORM model instances and JSON-compatible representations.
        The serializer is used for validating, serializing, and deserializing plugin data,
        especially when preparing data for API responses or manifest generation.

        If the serializer has not yet been instantiated, it will be created using the
        current plugin data. This ensures that the serializer always reflects the latest
        state of the plugin's data.

        :returns: An instance of ``PluginApiSerializer`` for the plugin data.
        :rtype: PluginApiSerializer

        :example:

            >>> plugin = ApiPlugin()
            >>> serializer = plugin.plugin_data_serializer
            >>> print(serializer.data)
            {'endpoint': '/api/v1/demos/stackademy/course-catalogue/', 'method': 'GET', ...}
        """
        if not self._plugin_data_serializer:
            self._plugin_data_serializer = PluginApiSerializer(self.plugin_data)
        return self._plugin_data_serializer

    @property
    def plugin_data_serializer_class(self) -> Type[PluginApiSerializer]:
        """
        Return the serializer class used for API plugin data.

        This property provides the class reference for the serializer that is responsible
        for converting API plugin data between Django ORM model instances and JSON-compatible
        representations. The serializer class is essential for validation, serialization,
        and deserialization of plugin data, especially when integrating with APIs or
        generating manifests.

        Use this property when you need to instantiate a new serializer for API plugin data,
        perform type checks, or access serializer-specific methods and attributes.

        :returns: The serializer class for API plugin data.
        :rtype: Type[PluginApiSerializer]

        :example:

            >>> plugin = ApiPlugin()
            >>> serializer_cls = plugin.plugin_data_serializer_class
            >>> serializer = serializer_cls(plugin.plugin_data)
            >>> isinstance(serializer, PluginApiSerializer)
            True
        """
        return PluginApiSerializer

    @property
    def plugin_data_django_model(self) -> Optional[SmarterDictType]:
        """
        Transform the Pydantic model to the PluginDataApi Django ORM model and return the plugin data definition as a JSON object.

        See the OpenAI documentation:
        https://platform.openai.com/docs/guides/function-calling?api-mode=prompt

        The Pydantic 'Parameters' model is not directly compatible with OpenAI's function calling schema,
        and our Django ORM model expects a dictionary format for the parameters. This method converts
        the Pydantic model to a dictionary suitable for creating a Django ORM model instance.

        :raises SmarterApiPluginError: If the plugin manifest or API data is missing or invalid.
        :raises SmarterConfigurationError: If the parameters are not in the expected format.
        :returns: A dictionary representing the PluginDataApi Django ORM model.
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
                connection: test_api_connection
                apiData:
                    endpoint: /v1/weather/{location}/
                    method: GET
                    headers:
                    - name: Accept
                      value: application/json
                    parameters:
                    - name: location
                      type: string
                      description: The city and state, e.g., San Francisco, CA
                      required: true
                    - name: unit
                      type: string
                      enum:
                      - Celsius
                      - Fahrenheit
                      description: The temperature unit to use.
                      required: false
                      default: Celsius
                    testValues:
                    - name: location
                      value: San Francisco, CA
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

        if not isinstance(self.manifest, SAMApiPlugin):
            raise SmarterApiPluginError(
                f"{self.formatted_class_name}.plugin_data_django_model() error: {self.name} plugin manifest is not available."
            )

        api_data = self.manifest.spec.apiData.model_dump() if self.manifest else None
        if not api_data:
            raise SmarterApiPluginError(
                f"{self.formatted_class_name}.plugin_data_django_model() error: {self.name} missing required API data."
            )
        api_data = {to_snake_case(key): value for key, value in api_data.items()}

        connection_name = self._manifest.spec.connection if self._manifest else None
        if connection_name:
            # recast the Pydantic model to the PluginDataApi Django ORM model
            api_data["connection"] = self._authorized_connection(connection_name)

        # recast the Pydantic model's parameters field
        # to conform to openai's function calling schema.
        recasted_parameters: SmarterDictType = {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        }
        parameters = self.manifest.spec.apiData.parameters if self.manifest and self.manifest.spec else None
        if parameters and not isinstance(parameters, list):
            raise SmarterConfigurationError(
                f"{self.formatted_class_name}.plugin_data_django_model() error: {self.name} parameters must be a list of dictionaries. Received: {parameters} {type(parameters)}"
            )
        if parameters:
            logger.debug("recasting parameters")
            for parameter in parameters:
                self._recast_parameter(parameter, recasted_parameters)

            api_data["parameters"] = recasted_parameters

        description = self._plugin_data_description()
        return {
            "plugin": self.plugin_meta,
            "description": description,
            **api_data,
        }  # type: ignore[call-arg]

    def _authorized_connection(self, connection_name: str) -> ApiConnection:
        """
        Return the plugin's ApiConnection, authorized for use, for :attr:`plugin_data_django_model`.

        It is the nearest that the plugin's owner may read: their own, their account's, or that of an
        account that shares with theirs, e.g. their organization's IT department.

        :param connection_name: The connection's name, from the manifest's ``spec.connection``.
        :returns: The ApiConnection.
        :raises SmarterApiPluginError: If there is no such connection that the owner may read.
        """
        plugin_data_apiconnection: Optional[ApiConnection] = None
        account = self.user_profile.cached_account if self.user_profile else None
        if self.user_profile:
            plugin_data_apiconnection = resolve_by_name_or_none(
                ApiConnection.objects, connection_name, self.user_profile  # type: ignore[arg-type]
            )
        if not plugin_data_apiconnection:
            raise SmarterApiPluginError(
                f"{self.formatted_class_name}.plugin_data_django_model() error: ApiConnection {connection_name} does not exist for account {account}, or is not shared with it."
            )

        plugin_data_apiconnection.authorize()
        return plugin_data_apiconnection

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
        Use Pydantic models to generate an example manifest for ApiPlugin.

        This class method creates a sample manifest dictionary for the ApiPlugin,
        illustrating the required structure and fields. The example manifest includes
        metadata, specification, and API query details, demonstrating how to configure
        the plugin for use within the Smarter platform.

        :param kwargs: Optional dictionary of additional fields to include in the manifest.
        :returns: A dictionary representing the example manifest for the ApiPlugin.
        :rtype: dict

        See Also:

        - :py:class:`smarter.lib.manifest.enum.SAMKeys`
        - :py:class:`smarter.lib.manifest.enum.SAMMetadataKeys`
        - :py:class:`smarter.apps.backoffice.llmtool.manifest.models.api_plugin.model.SAMApiPlugin`
        - :py:class:`smarter.apps.backoffice.llmtool.manifest.models.common.plugin.enum.SAMPluginClasses`
        - :py:class:`smarter.apps.backoffice.llmtool.manifest.models.common.plugin.enum.SAMPluginCommonSpecSelectorKeyDirectiveValues`
        - :py:class:`smarter.apps.backoffice.llmtool.manifest.models.common.plugin.enum.SAMPluginCommonSpecPromptKeys`
        """
        # build out the sub-models first
        metadata = SAMPluginCommonMetadata(
            name="api_example",
            pluginClass=SAMPluginClasses.API.value,
            description="Get additional information about courses available at Stackademy.",
            version="0.1.0",
            tags=["api", "rest"],
            annotations={
                "smarter.sh/created_by": "smarter_api_plugin_broker",
                "smarter.sh/plugin": "api_example",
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
        api_data = ApiData(
            endpoint="/stackademy/course-catalogue/",
            method="GET",
            urlParams=[
                UrlParam(
                    key="max_cost",
                    value="500.00",
                ),
                UrlParam(
                    key="description",
                    value="Python",
                ),
            ],
            headers=[
                RequestHeader(name="X-Debug-Request", value="true"),
                RequestHeader(name="X-API-Key", value="your_api_key_here"),
                RequestHeader(name="Content-Type", value="application/json"),
                RequestHeader(name="Accept", value="application/json"),
                RequestHeader(name="X-Request-ID", value="12345"),
            ],
            body={},
            parameters=[
                Parameter(
                    name="max_cost",
                    type=ParameterType.STRING,
                    description="A ceiling on the maximum cost of the course.",
                    required=False,
                    default="500.00",
                ),
                Parameter(
                    name="description",
                    type=ParameterType.STRING,
                    description="A keyword to search for in the course description.",
                    required=False,
                    default="Python",
                ),
            ],
            testValues=[
                TestValue(
                    name="max_cost",
                    value="500.00",
                ),
                TestValue(
                    name="description",
                    value="Python",
                ),
            ],
            limit=100,
        )

        spec = SAMApiPluginSpec(
            selector=selector,
            prompt=prompt,
            connection=connection,
            apiData=api_data,
        )
        status = SAMPluginCommonStatus(
            accountNumber="0123456789",
            username=smarter_settings.platform_admin_username,
            recordLocator="abc123def456",
            created=datetime(2024, 1, 1, 0, 0, 0),
            modified=datetime(2024, 1, 1, 0, 0, 0),
        )

        # build the full Pydantic model from the sub-models
        sam_api_plugin = SAMApiPlugin(
            apiVersion=SmarterApiVersions.V1,
            kind=MANIFEST_KIND,
            metadata=metadata,
            spec=spec,
            status=status,
        )

        return json.loads(sam_api_plugin.model_dump_json())

    @property
    def uses_end_user(self) -> bool:
        """
        Whether the endpoint, or a value of the ``urlParams``, ``headers`` or ``body``, contains ``{smarter_user_id}``.

        See :mod:`smarter.apps.backoffice.llmtool.end_user`.
        """
        data = self.plugin_data
        if not data:
            return False
        return any(mentions_user_id(part) for part in (data.endpoint, data.url_params, data.headers, data.body))

    def permitted_arguments(self, arguments: SmarterDictType) -> SmarterDictType:
        """
        Return the LLM's arguments that the request may contain.

        A plugin that asks for the signed-in user's own data ignores any argument that its manifest doesn't declare,
        which could name somebody else. Any other plugin sends them all.

        :param arguments: The LLM's arguments.
        :returns: The permitted arguments.
        """
        if not self.uses_end_user:
            return arguments
        parameters = self.plugin_data.parameters if self.plugin_data else None
        declared = (parameters or {}).get("properties") or {}
        return {name: value for name, value in arguments.items() if name in declared}

    def resolved_endpoint(self, arguments: SmarterDictType, user_id: Optional[str]) -> tuple[str, set[str]]:
        """
        Replace the placeholders of the endpoint, e.g. ``/v1/weather/{location}/``.

        :param arguments: The LLM's arguments.
        :param user_id: The signed-in user's id, or None to leave ``{smarter_user_id}`` as it is.
        :returns: The endpoint, and the names of the arguments that it used.
        :raises SmarterApiPluginError: If the endpoint isn't a string, an argument is missing, or the user's id can't be
            part of a path.
        """
        endpoint = self.plugin_data.endpoint if self.plugin_data else None
        if not isinstance(endpoint, str):
            raise SmarterApiPluginError(
                f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} endpoint must be a string."
            )
        used: set[str] = set()

        def replacement(match: re.Match[str]) -> str:
            name = match.group(1)
            if name == USER_ID_PARAMETER:
                return USER_ID_PLACEHOLDER if user_id is None else path_segment(user_id)
            if name not in arguments:
                raise SmarterApiPluginError(
                    f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} missing a value for endpoint placeholder '{name}'."
                )
            used.add(name)
            return quote(str(arguments[name]), safe="")

        try:
            # \{(\w+)\} means "a name of letters, digits and underscores, in braces". group(1) is the name.
            resolved = re.sub(r"\{(\w+)\}", replacement, endpoint)
        except ValueError as e:
            raise SmarterApiPluginError(f"{self.name}: {e}") from e
        return resolved, used

    def resolved_request(self, arguments: SmarterDictType, user_id: Optional[str]) -> ApiPluginRequest:
        """
        Build the request from the manifest, the LLM's arguments and the signed-in user's id.

        :param arguments: The LLM's arguments.
        :param user_id: The user's id, for every ``{smarter_user_id}`` of the manifest, or None to leave it as it is,
            for a request that is logged or is part of a cache key. The LLM's arguments are never searched for it.
        :returns: The request.
        :raises SmarterApiPluginError: If the endpoint can't be resolved.
        """
        data = required(self.plugin_data, "plugin_data")
        arguments = self.permitted_arguments(arguments)
        endpoint, used = self.resolved_endpoint(arguments, user_id)
        arguments = {name: value for name, value in arguments.items() if name not in used}

        method = (data.method or SmarterHttpMethods.GET).upper()
        headers = {str(header["name"]): str(header["value"]) for header in data.headers or []}
        url_params = {str(url_param["key"]): url_param["value"] for url_param in data.url_params or []}
        body = data.body

        has_body = method in (SmarterHttpMethods.POST, SmarterHttpMethods.PUT, SmarterHttpMethods.PATCH)
        if has_body and isinstance(body, (dict, type(None))):
            body_arguments, url_arguments = arguments, {}
        else:
            body_arguments, url_arguments = {}, arguments

        # each static value is compared with the arguments before its {smarter_user_id} is replaced.
        merged_url_params = merge_arguments(url_params, url_arguments)
        if body_arguments or isinstance(body, dict):
            body = merge_arguments(body or {}, body_arguments)
        if user_id is not None:
            headers = with_user_id(headers, user_id, encode=header_value)
            merged_url_params = self.with_static_user_id(merged_url_params, url_params, user_id)
            if isinstance(body, dict):
                body = self.with_static_user_id(body, data.body or {}, user_id)
            else:
                body = with_user_id(body, user_id)
        return ApiPluginRequest(
            method=method, endpoint=endpoint, url_params=merged_url_params, headers=headers, body=body
        )

    @staticmethod
    def with_static_user_id(merged: SmarterDictType, static: SmarterDictType, user_id: str) -> SmarterDictType:
        """
        Replace ``{smarter_user_id}`` in the values that come from the manifest, and in no argument of the LLM's.

        :param merged: The static values and the LLM's arguments, from :func:`merge_arguments`.
        :param static: The static values.
        :param user_id: The user's id.
        :returns: A new dict.
        """
        resolved = dict(merged)
        for name, value in static.items():
            if mentions_user_id(value):
                resolved[name] = with_user_id(value, user_id)
        return resolved

    def create(self):
        """
        Create the plugin in the database.

        This method handles the creation of the API plugin in the database by invoking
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

    # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    def tool_call_fetch_plugin_response(
        self, function_args: Union[SmarterDictType, list, str, None]
    ) -> Optional[Union[SmarterDictType, list, str]]:
        """
        Fetch information from a Plugin object in response to an OpenAI API tool call.

        This method processes the arguments received from an OpenAI function call,
        builds an HTTP request from the plugin's API data, sends it to the remote
        REST API server via the plugin's :py:class:`smarter.apps.backoffice.connection.models.ApiConnection`,
        and returns the JSON response.

        Arguments are mapped onto the request as follows:

        1. Arguments whose names match a ``{placeholder}`` in the endpoint are URL encoded and
           interpolated into the endpoint path, e.g. ``/v1/weather/{location}/``.
        2. For ``GET`` and ``DELETE`` requests, all remaining arguments are appended to the static
           ``urlParams`` as URL query string parameters.
        3. For ``POST``, ``PUT`` and ``PATCH`` requests, all remaining arguments are merged into the
           static JSON ``body``, provided that the body is a JSON object. Otherwise they are sent
           as URL query string parameters.

        Arguments with a ``null`` value are omitted, since these are optional parameters for
        which the LLM did not provide a value. Static ``headers`` from the manifest are sent
        with every request, and authentication headers are added by the connection.

        See the OpenAI documentation:
        https://platform.openai.com/docs/assistants/tools/function-calling/quickstart

        **Example tool call payload:**

        .. code-block:: python

            "tool_calls": [
                {
                    "id": "call_1Ucn2R5WmBh7TtoE197SsP3p",
                    "function": {
                        "arguments": "{\"description\":\"Python\",\"max_cost\":\"500.00\"}",  # these are the function_args
                        "name": "smarter_plugin_0000004468"
                    },
                    "type": "function"
                }
            ]

        **Resulting HTTP request, for the example manifest:**

        .. code-block:: text

            GET {base_url}/api/v1/demos/stackademy/course-catalogue/?max_cost=500.00&description=Python

        :param function_args: Arguments for the function call, as a dict, list, or JSON string.
        :return: The JSON response of the API request as a dict or list, or an empty string if the request failed or returned no results.
        :raises SmarterApiPluginError: If plugin data or API connection is invalid, arguments are malformed, or a required endpoint placeholder is missing.

        Sends the ApiPlugin request lifecycle signals, from ``api_plugin_request_started`` to
        ``api_plugin_request_completed``. See :py:mod:`smarter.apps.backoffice.llmtool.plugin.request`.
        """
        with PluginRequest(
            API_PLUGIN_REQUEST_SIGNALS, sender=self.__class__, plugin=self, function_args=function_args
        ) as plugin_request:
            logger.debug("called.")

            if not self.plugin_data:
                raise SmarterApiPluginError(
                    f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} plugin data is not available."
                )
            api_connection = self.plugin_data.connection
            if not isinstance(api_connection, ApiConnection):
                raise SmarterApiPluginError(
                    f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} plugin data ApiConnection is not a valid ApiConnection instance."
                )

            # combine the arguments into a single dictionary, omitting
            # optional parameters for which the LLM did not provide a value.
            params = self._merged_function_args(function_args)

            user = self.required_end_user()
            # the request, and the same request without the user's id, for the logs and the cache key.
            request = self.resolved_request(params, user.user_id if user else None)
            loggable = self.resolved_request(params, None)
            method = request.method
            endpoint = loggable.endpoint

            limit = (
                self.plugin_data.limit
                if self.plugin_data.limit and self.plugin_data.limit < MAX_API_RESULTS
                else MAX_API_RESULTS
            )

            logger.debug(
                "sending remote API request: %s %s params=%s",
                method,
                endpoint,
                loggable.url_params,
            )

            # whether the response came from the remote API, rather than from the cache.
            executed: list[bool] = []

            def execute_request() -> Union[SmarterDictType, list[Any]]:
                executed.append(True)
                api_connection.last_status_code = None
                retval = api_connection.execute_query(
                    endpoint=request.endpoint,
                    params=request.url_params,
                    limit=limit,
                    method=method,
                    headers=request.headers,
                    body=request.body,
                )
                self._signal_authentication(plugin_request, api_connection)
                if not isinstance(retval, (dict, list)):
                    # raise rather than return so that failed requests are never cached.
                    raise SmarterApiPluginError(
                        f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} API request failed: {method} {endpoint}"
                    )
                return retval

            @cache_results(timeout=PluginCacheTtl.API)
            def get_cached_api_response(
                connection_id: int, method: str, endpoint: str, request_json: str, user_key: str
            ) -> Union[SmarterDictType, list[Any]]:
                retval = execute_request()
                logger.debug(
                    "fetched and cached API response for request: %s %s",
                    method,
                    endpoint,
                )
                return retval

            try:
                if method == SmarterHttpMethods.GET:
                    # the cache key must include everything that can alter the response, including the user
                    # whose id the request contains.
                    request_json = json.dumps(
                        {"params": loggable.url_params, "headers": loggable.headers, "limit": limit}, sort_keys=True
                    )
                    user_key = user.key if user else ""
                    retval = get_cached_api_response(api_connection.pk, method, endpoint, request_json, user_key)
                else:
                    retval = execute_request()
            except SmarterApiPluginError as e:
                logger.warning("%s. Returning empty string.", e)
                plugin_request.failed(error=str(e))
                return ""

            response = self._api_response(plugin_request, retval, executed, method, endpoint)
            return response

    def _api_response(
        self,
        plugin_request: PluginRequest,
        retval: Union[SmarterDictType, list[Any]],
        executed: list[bool],
        method: str,
        endpoint: str,
    ) -> Union[SmarterDictType, list, str]:
        """
        Return the remote API's response to the LLM, and send the ``responded`` signal.

        :param plugin_request: The request's lifecycle, which sends the signal.
        :param retval: The remote API's response.
        :param executed: Holds ``True`` if the response came from the remote API, rather than from the cache.
        :param method: The request's HTTP method.
        :param endpoint: The request's endpoint, without the user's id.
        :returns: The response, or an empty string if it is empty.
        :raises SmarterApiPluginError: If the response is not a str, list or dict.
        """
        if not retval:
            logger.warning(
                "API request returned no results. Returning empty string.",
            )
            plugin_request.responded(response="", cached=not executed, method=method, endpoint=endpoint)
            return ""
        if not isinstance(retval, (str, list, dict)):
            raise SmarterApiPluginError(
                f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} API request returned an unexpected type: {type(retval)}. Expected str, list, or dict."
            )
        plugin_request.responded(response=retval, cached=not executed, method=method, endpoint=endpoint)
        return retval

    def _merged_function_args(self, function_args: Union[SmarterDictType, list, str, None]) -> SmarterDictType:
        """
        Combine a tool call's arguments into a single dictionary, for :meth:`tool_call_fetch_plugin_response`.

        Arguments with a ``null`` value are omitted, since these are optional parameters for
        which the LLM did not provide a value.

        :param function_args: The arguments, as a dict, a list of dicts, or a JSON string of either.
        :returns: The arguments, by name.
        :raises SmarterApiPluginError: If the arguments are not valid JSON, nor a dict or a list of dicts.
        """
        function_args = function_args or []
        if isinstance(function_args, str):
            try:
                function_args = json.loads(function_args)
            except json.JSONDecodeError as e:
                raise SmarterApiPluginError(
                    f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} function_args is not a valid JSON string. Error: {e}"
                ) from e
        if isinstance(function_args, dict):
            function_args = [function_args]

        if not isinstance(function_args, list):
            raise SmarterApiPluginError(
                f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} function_args must be a dict or a JSON string."
            )

        params: SmarterDictType = {}
        for d in function_args:
            if not isinstance(d, dict):
                raise SmarterApiPluginError(
                    f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} function_args must be a list of dictionaries."
                )
            params.update(d)
        params = {key: value for key, value in params.items() if value is not None}
        return params

    @staticmethod
    def _signal_authentication(plugin_request: PluginRequest, api_connection: ApiConnection) -> None:
        """
        Send the signal of whether the remote API accepted the connection's credentials.

        A 401 or 403 status sends ``authentication_failed``; any other status sends
        ``authenticated``. No status, when the request did not reach the API, sends neither.

        :param plugin_request: The request's lifecycle, which sends the signals.
        :param api_connection: The connection, whose ``last_status_code`` is the response's status.
        :returns: None
        """
        status_code = api_connection.last_status_code
        if status_code in (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN):
            plugin_request.authentication_failed(
                connection=api_connection.name,
                auth_method=api_connection.auth_method,
                status_code=status_code,
                error=f"HTTP {status_code}",
            )
        elif status_code is not None:
            plugin_request.authenticated(
                connection=api_connection.name,
                auth_method=api_connection.auth_method,
                status_code=status_code,
            )

    def to_json(self, version: str = "v1") -> Optional[SmarterDictType]:
        """
        Serialize the ApiPlugin instance to a JSON-compatible dictionary suitable for Pydantic import.

        This method transforms the plugin's internal state, including its manifest and data,
        into a dictionary format that can be used to instantiate a Pydantic model. This is
        primarily used for rendering a plugin manifest for the Smarter API, enabling
        interoperability between Django ORM models and Pydantic schemas.

        The output includes all relevant plugin fields, with the API data section populated
        from the plugin's serializer. This ensures that the manifest is complete and
        conforms to the expected schema for API consumption or further validation.

        :param version: The API version to use for serialization. Only "v1" is supported.
        :type version: str

        :returns: A dictionary representing the plugin in JSON format, or ``None`` if the plugin is not ready.
        :rtype: Optional[SmarterDictType]

        :raises SmarterPluginError: If the plugin is not ready, the data is not a valid JSON object, or an unsupported version is specified.

        :note:
            The returned dictionary is structured for compatibility with Pydantic models and
            the Smarter API manifest specification. The API data is injected from the plugin's
            serializer to ensure accurate representation.

        :example:

            >>> plugin = ApiPlugin()
            >>> manifest_json = plugin.to_json()
            >>> print(manifest_json["spec"]["apiData"]["endpoint"])
            /api/v1/demos/stackademy/course-catalogue/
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
                # the api serializer does not include parameters nor test values.
                retval[SAMKeys.SPEC.value][self.data_key]["testValues"] = (
                    self.plugin_data.test_values if self.plugin_data else None
                )
                # the connection is a top-level spec field in the manifest, not a field of the data section.
                retval[SAMKeys.SPEC.value]["connection"] = (
                    self.plugin_data.connection.name if self.plugin_data and self.plugin_data.connection else None
                )
                return json.loads(json.dumps(retval))
            raise SmarterPluginError(f"Invalid version: {version}")
        return None
