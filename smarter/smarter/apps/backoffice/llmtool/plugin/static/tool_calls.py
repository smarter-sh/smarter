"""A StaticPlugin's tool calls: the value of its static data that the LLM asked for."""

from typing import Any, Union

from smarter.apps.backoffice.llmtool.models import PluginDataStatic
from smarter.apps.backoffice.llmtool.plugin.base import SmarterPluginError
from smarter.apps.backoffice.llmtool.signals import plugin_called, plugin_responded
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json, logging
from smarter.lib.typing import SmarterDictType

from .common import should_log
from .inquiry import StaticPluginInquiry

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class StaticPluginToolCalls(StaticPluginInquiry):
    """A StaticPlugin's tool calls: the value of its static data that the LLM asked for."""

    def tool_call_fetch_plugin_response(
        self, function_args: Union[SmarterDictType, str, None]
    ) -> Union[SmarterDictType, list, str]:
        """
        Fetch a response from the StaticPlugin based on the provided inquiry type.

        This method retrieves the value associated with the specified ``inquiry_type`` from the plugin's
        static data. It is the handler for the OpenAI function calling tool defined by :attr:`custom_tool`.

        See the OpenAI documentation:
        https://platform.openai.com/docs/assistants/tools/function-calling/quickstart

        The method:

        - Accepts the arguments as a dict, or as the JSON string sent by OpenAI.
        - Ensures that the ``inquiry_type`` argument is present and is a string.
        - Verifies that the plugin is in a ready state and that plugin data is available.
        - Emits ``plugin_called`` when the plugin is called and ``plugin_responded`` when it responds.
        - Looks up the value for the inquiry type in the static data, including in nested dicts.
        - Converts the value to a dict, list or str. See :meth:`to_tool_response`.

        **Example tool call payload:**

        .. code-block:: python

            "tool_calls": [
                {
                    "id": "call_1Ucn2R5WmBh7TtoE197SsP3p",
                    "function": {
                        "arguments": "{\"inquiry_type\":\"couponCodes\"}",  # these are the function_args
                        "name": "smarter_plugin_0000004468"
                    },
                    "type": "function"
                }
            ]

        :param function_args: The function arguments, which must include ``inquiry_type``.
        :type function_args: Union[SmarterDictType, str, None]
        :return: The static data for the inquiry type.
        :rtype: Union[dict, list, str]
        :raises SmarterPluginError: If the arguments are malformed, the inquiry type is missing, not a string or
            not found in the static data, or if the plugin is not ready or lacks data.
        """
        inquiry_type = self._inquiry_type(function_args)

        if not self.ready:
            raise SmarterPluginError(
                f"Plugin {self.name} is not in a ready state.",
            )

        if not self.plugin_data:
            raise SmarterPluginError(
                f"Plugin {self.name} is not ready. Plugin data is not available.",
            )

        plugin_called.send(
            sender=self.tool_call_fetch_plugin_response,
            plugin=self,
            inquiry_type=inquiry_type,
        )

        return_data = self._static_return_data(self.plugin_data)

        found, value = self.find_inquiry_value(return_data, inquiry_type)
        if not found:
            raise SmarterPluginError(
                f"Plugin {self.name} does not have a return value for inquiry_type: {inquiry_type}. Available inquiry types are: {self.inquiry_types}.",
            )
        if value is None:
            logger.warning(
                "plugin %s return value for inquiry_type %s is None. Returning empty string.",
                self.name,
                inquiry_type,
            )

        retval = self.to_tool_response(value)
        plugin_responded.send(
            sender=self.tool_call_fetch_plugin_response,
            plugin=self,
            inquiry_type=inquiry_type,
            response=retval,
        )
        return retval

    @classmethod
    def to_tool_response(cls, value: Any) -> Union[SmarterDictType, list, str]:
        """
        Convert a static data value to a tool call response.

        - dicts and lists are returned as-is.
        - strings containing a JSON object or array are decoded. All other strings are returned as-is.
        - ``None`` is returned as an empty string.
        - all other scalars (numbers, booleans) are returned as their JSON string representation.

        :param value: A value from the static data.
        :type value: Any
        :return: The tool call response.
        :rtype: Union[dict, list, str]
        """
        if isinstance(value, (dict, list)):
            return value
        if value is None:
            return ""
        if isinstance(value, str):
            # only decode json objects and arrays. decoding every string would
            # turn values like "42", "true" or "null" into python scalars.
            if value.strip()[:1] in ("{", "["):
                try:
                    decoded = json.loads(value)
                    if isinstance(decoded, (dict, list)):
                        return decoded
                except json.JSONDecodeError:
                    pass
            return value
        return json.dumps(value)

    def _static_return_data(self, plugin_data: PluginDataStatic) -> SmarterDictType:
        """
        Return the plugin's static data, for :meth:`tool_call_fetch_plugin_response`.

        :param plugin_data: The plugin's data.
        :return: The static data.
        :raises SmarterPluginError: If the static data is invalid, or is not a dict.
        """
        try:
            return_data = plugin_data.sanitized_return_data(self.params)
        except SmarterValueError as e:
            raise SmarterPluginError(f"Plugin {self.name} static data is invalid: {e}") from e
        if not isinstance(return_data, dict):
            raise SmarterPluginError(
                f"Plugin {self.name} return data is not a dictionary.",
            )
        return return_data
