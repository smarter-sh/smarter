"""A plugin as a tool that an LLM calls."""

from abc import abstractmethod
from functools import cached_property
from typing import Any, Optional, Union

from smarter.apps.backoffice.llmtool.end_user import EndUser, current_end_user
from smarter.apps.backoffice.llmtool.plugin.base.common import SmarterPluginError
from smarter.apps.backoffice.llmtool.plugin.base.readiness import PluginReadiness
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib.openai.enum import OpenAIToolCall, OpenAIToolTypes
from smarter.lib.typing import SmarterDictType


class PluginTools(PluginReadiness):
    """A plugin's tool definition for OpenAI function calling, its parameters, and the call itself."""

    @property
    def uses_end_user(self) -> bool:
        """
        Whether the plugin needs the id of the chat's signed-in user.

        Such a plugin is offered to the LLM only in an authenticated session. See
        :mod:`smarter.apps.backoffice.llmtool.end_user`.

        :returns: False, unless the kind of plugin says otherwise.
        """
        return False

    def required_end_user(self) -> Optional[EndUser]:
        """
        Return the chat's signed-in user, for a plugin that needs to know.

        :returns: The user, or None for a plugin that doesn't, whose results are the same for everyone.
        :raises SmarterPluginError: If the plugin needs the user, and the session is anonymous. The LLM was never
            offered the plugin, so this is a bug in its caller.
        """
        if not self.uses_end_user:
            return None
        user = current_end_user()
        if user is None:
            raise SmarterPluginError(f"{self.name} needs the chat's signed-in user, and the session is anonymous.")
        return user

    @cached_property
    def custom_tool(self) -> SmarterDictType:
        """
        Return the plugin tool definition for OpenAI function calling.

        See the OpenAI documentation:
        https://platform.openai.com/docs/assistants/tools/function-calling/quickstart

        **Example:**

        .. code-block:: python

            tools = [
                {
                    "type": "function",
                    "function": {
                        "name": "get_current_temperature",
                        "description": "Get the current temperature for a specific location",
                        "parameters": {
                            "type": "object",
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
                    }
                }
            ]

        .. seealso::

            - :class:`smarter.lib.openai.enum.OpenAIToolCall`
            - :class:`smarter.lib.openai.enum.OpenAIToolTypes`
        """
        if not self.ready:
            raise SmarterPluginError(
                f"{self.formatted_pluginbase_class_name}.custom_tool() error: {self.name} plugin is not ready."
            )
        if not self.plugin_data:
            raise SmarterPluginError(
                f"{self.formatted_pluginbase_class_name}.custom_tool() error: {self.name} plugin data is not available."
            )
        if not isinstance(self.plugin_data.parameters, dict):
            raise SmarterConfigurationError(
                f"{self.formatted_pluginbase_class_name}.custom_tool() error: {self.name} parameters must be a dictionary."
            )

        return {
            OpenAIToolCall.TYPE.value: OpenAIToolTypes.FUNCTION.value,
            OpenAIToolCall.FUNCTION.value: {
                OpenAIToolCall.NAME.value: self.function_calling_identifier,
                OpenAIToolCall.DESCRIPTION.value: self.plugin_data.description,
                OpenAIToolCall.PARAMETERS.value: self.function_parameters,
            },
        }

    @property
    def function_calling_identifier(self) -> str:
        """
        Return the function calling plugin.

        :return: The function calling plugin identifier.
        :rtype: str

        :raises SmarterPluginError: If the plugin is not ready.
        """
        if not self.ready:
            raise SmarterPluginError("Plugin is not ready.")
        suffix = str(self.id).zfill(10)
        return f"{smarter_settings.function_calling_identifier_prefix}_{suffix}"

    @property
    def function_parameters(self) -> Optional[SmarterDictType]:
        """
        Fetch the function parameters from the Django model.

        Return the function parameters in a dictionary
        formatted according to the OpenAI function calling schema.

        :return: The function parameters as a dictionary.
        :rtype: Optional[SmarterDictType]
        """
        if not self.plugin_data:
            raise SmarterPluginError(
                f"{self.formatted_pluginbase_class_name}.function_parameters() error: {self.name} plugin data is not available."
            )
        retval = self.plugin_data.parameters
        if not isinstance(retval, dict):
            raise SmarterConfigurationError(
                f"{self.formatted_pluginbase_class_name}.function_parameters() error: {self.name} parameters must be a dictionary."
            )

        if "required" not in retval.keys():
            retval["required"] = []  # type: ignore[index]

        return retval

    @abstractmethod
    def tool_call_fetch_plugin_response(
        self, function_args: SmarterDictType
    ) -> Optional[Union[SmarterDictType, list, str]]:
        """
        Fetch information from a Plugin object.

        :param function_args: The function arguments from the OpenAI function call.
        :type function_args: SmarterDictType
        :return: The plugin response as a string.
        :rtype: Optional[Union[dict, list, str]]

        :raises NotImplementedError: If not implemented in a subclass.
        """
        raise NotImplementedError("tool_call_fetch_plugin_response() must be implemented in a subclass of PluginBase.")

    @classmethod
    def parameter_factory(
        cls,
        name: str,
        data_type: str,
        description: str,
        enum: Optional[list] = None,
        required: Optional[bool] = False,
        default: Any = None,
    ) -> SmarterDictType:
        """
        Factory method to create a parameter dictionary for the SQL plugin.

        :param name: The name of the parameter.
        :type name: str
        :param data_type: The data type of the parameter.
        :type data_type: str
        :param description: The description of the parameter.
        :type description: str
        :param enum: An optional list of enumerated values for the parameter.
        :type enum: Optional[list]
        :param required: Whether the parameter is required. Default is False.
        :type required: Optional[bool]
        :param default: The default value of the parameter. Default is None.
        :type default: Any
        :return: A dictionary representing the parameter.
        :rtype: SmarterDictType
        """
        retval = {
            "name": name,
            "type": data_type,
            "description": description,
            "required": required,
            "default": default,
        }
        if enum:
            if not isinstance(enum, list):
                raise SmarterConfigurationError(
                    f"{cls.formatted_class_name}.parameter_factory() error: {name} enum must be a list."
                )
            retval["enum"] = enum
        return retval

    @classmethod
    def parameters_to_manifest(
        cls, parameters: Optional[Union[SmarterDictType, list[SmarterDictType]]]
    ) -> Optional[list[SmarterDictType]]:
        """
        Convert plugin parameters from the OpenAI function calling schema, as stored in the.

        Django ORM, back to the list of parameters used in a plugin manifest.

        This is the inverse of the recasting performed by ``plugin_data_django_model``
        in the SqlPlugin and ApiPlugin subclasses.

        :param parameters: The parameters in OpenAI function calling schema. A list is assumed to already be in manifest format.
        :type parameters: Optional[Union[SmarterDictType, list[SmarterDictType]]]
        :return: A list of manifest parameters, or ``None`` if there are no parameters.
        :rtype: Optional[list[SmarterDictType]]

        **Example:**

        .. code-block:: python

            PluginBase.parameters_to_manifest(
                {
                    "type": "object",
                    "properties": {
                        "unit": {"type": "string", "description": "The unit.", "enum": ["Celsius", "Fahrenheit"]}
                    },
                    "required": ["unit"],
                    "additionalProperties": False,
                }
            )
            # [{"name": "unit", "type": "string", "description": "The unit.", "required": True, "default": None, "enum": ["Celsius", "Fahrenheit"]}]
        """
        if not parameters:
            return None
        if isinstance(parameters, list):
            return parameters
        required = set(parameters.get("required") or [])
        return [
            cls.parameter_factory(
                name=name,
                data_type=definition.get("type"),
                description=definition.get("description", ""),
                enum=definition.get("enum"),
                required=name in required,
                default=definition.get("default"),
            )
            for name, definition in (parameters.get("properties") or {}).items()
        ]
