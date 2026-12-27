"""
A plugin as a tool that an LLM calls, through OpenAI's function calling.

A prompt sends the tool's definition to the LLM. When the LLM calls the tool,
:meth:`PluginTools.tool_call_fetch_plugin_response` returns the plugin's data, which is sent back to the LLM.
"""

from abc import abstractmethod
from functools import cached_property
from typing import Any, Optional, Union

from smarter.apps.backoffice.llmtool.end_user import EndUser, current_end_user
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib.openai.enum import OpenAIToolCall, OpenAIToolTypes
from smarter.lib.typing import SmarterDictType

from .common import SmarterPluginError
from .readiness import PluginReadiness


class PluginTools(PluginReadiness):
    """
    The part of a plugin that defines its tool, and that answers the LLM's calls.

    Each kind of plugin overrides :meth:`tool_call_fetch_plugin_response`. Those whose arguments aren't the
    ``parameters`` of their data, e.g. the StaticPlugin, override :attr:`custom_tool` too.
    """

    @property
    def uses_end_user(self) -> bool:
        """
        Return whether the plugin needs the id of the chat's signed-in user.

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
        Return the definition of the plugin's tool, for OpenAI's function calling.

        .. code-block:: python

            {
                "type": "function",
                "function": {
                    "name": "smarter_plugin_0000000042",
                    "description": "Get the current temperature of a place.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "location": {"type": "string", "description": "The city, e.g. San Francisco, CA"},
                            "unit": {"type": "string", "enum": ["Celsius", "Fahrenheit"]},
                        },
                        "required": ["location"],
                    },
                },
            }

        See https://platform.openai.com/docs/guides/function-calling.

        :returns: The definition: :attr:`function_calling_identifier`, and the description and parameters of the
            plugin's data.
        :raises SmarterPluginError: If the plugin is not ready, or has no data.
        :raises SmarterConfigurationError: If its parameters are not a dict.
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
        Return the name by which the LLM calls the plugin's tool.

        :returns: The platform's prefix, and the plugin's id in ten digits, e.g. ``smarter_plugin_0000000042``.
        :raises SmarterPluginError: If the plugin is not ready.
        """
        if not self.ready:
            raise SmarterPluginError("Plugin is not ready.")
        suffix = str(self.id).zfill(10)
        return f"{smarter_settings.function_calling_identifier_prefix}_{suffix}"

    @property
    def function_parameters(self) -> Optional[SmarterDictType]:
        """
        Return the JSON Schema of the tool's arguments.

        :returns: The ``parameters`` of the plugin's data, with an empty ``required`` if they have none.
        :raises SmarterPluginError: If the plugin has no data.
        :raises SmarterConfigurationError: If the parameters are not a dict.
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
        Answer the LLM's call of the plugin's tool.

        :param function_args: The call's arguments.
        :returns: What the LLM is told: a dict, a list or text.
        :raises NotImplementedError: If the subclass doesn't implement it.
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
        Return a parameter, as a plugin's manifest has it.

        :param name: The parameter's name.
        :param data_type: Its type, e.g. ``string``.
        :param description: What it means, for the LLM.
        :param enum: The values that it can have, if they are limited.
        :param required: Whether the LLM must give it.
        :param default: Its value when the LLM gives none.
        :returns: The parameter.
        :raises SmarterConfigurationError: If ``enum`` is not a list.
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
        Convert stored parameters, in OpenAI's function calling schema, to a manifest's list of parameters.

        Django ORM, back to the list of parameters used in a plugin manifest.

        This is the inverse of the recasting performed by ``plugin_data_django_model`` in the SqlPlugin and ApiPlugin
        subclasses.

        :param parameters: The parameters in OpenAI function calling schema. A list is assumed to already be in manifest
            format.
        :returns: A list of manifest parameters, or ``None`` if there are no parameters.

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
