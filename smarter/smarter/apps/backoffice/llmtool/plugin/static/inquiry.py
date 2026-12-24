"""A StaticPlugin's inquiry types: its tool's one argument, and how the data's value for each is found."""

from typing import Any, Optional, Union

from smarter.apps.backoffice.llmtool.plugin.base import SmarterPluginError
from smarter.lib import json
from smarter.lib.typing import SmarterDictType

from .records import StaticPluginRecords


class StaticPluginInquiry(StaticPluginRecords):
    """A StaticPlugin's inquiry types: its tool's one argument, and how the data's value for each is found."""

    @property
    def inquiry_types(self) -> list[str]:
        """
        Return the inquiry types that the LLM can request from this plugin.

        The inquiry types are the keys of ``staticData``, including the keys of nested dicts,
        without duplicates. Keys inside lists are not inquiry types. Their order is the order
        in which the database returns the static data. They are presented to the LLM as the
        ``enum`` of the ``inquiry_type`` function parameter, and each one can be resolved by
        :meth:`tool_call_fetch_plugin_response`.

        :return: The inquiry types, or an empty list if the plugin data is not available.
        :rtype: list[str]

        **Example:**

        .. code-block:: yaml

            staticData:
              contact:
                - name: Willy Wonka
              biographical: >
                Willy Wonka is a fictional character ...
              hours:
                weekdays: 9am - 5pm
                weekends: closed

        .. code-block:: python

            plugin.inquiry_types
            # ['contact', 'biographical', 'hours', 'weekdays', 'weekends']
        """
        keys = self.plugin_data.return_data_keys if self.plugin_data else None
        return list(dict.fromkeys(str(key) for key in keys or []))

    @property
    def custom_tool(self) -> Optional[SmarterDictType]:  # type: ignore[override]
        """
        Return the plugin tool definition for OpenAI function calling.

        The tool takes a single required parameter, ``inquiry_type``, whose ``enum`` is
        :attr:`inquiry_types`. The ``enum`` is omitted if the plugin has no inquiry types,
        since a null ``enum`` is not a valid JSON schema.

        See the OpenAI documentation:
        https://platform.openai.com/docs/assistants/tools/function-calling/quickstart

        :return: The tool definition, or ``None`` if the plugin is not ready.
        :rtype: Optional[SmarterDictType]

        **Example:**

        .. code-block:: python

            tool = {
                "type": "function",
                "function": {
                    "name": "smarter_plugin_0000000042",
                    "description": "Get additional information about the Everlasting Gobstopper ...",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "inquiry_type": {
                                "type": "string",
                                "enum": ["contact", "biographical", "salesPromotions", "couponCodes"],
                            },
                        },
                        "required": ["inquiry_type"],
                    },
                },
            }
        """
        if not self.ready:
            return None
        description = None
        if self.plugin_data:
            description = self.plugin_data.description
        if not description and self.plugin_meta:
            description = self.plugin_meta.description
        if not description:
            description = "Static Plugin"
        inquiry_type: SmarterDictType = {"type": "string"}
        if self.inquiry_types:
            inquiry_type["enum"] = self.inquiry_types
        return {
            "type": "function",
            "function": {
                "name": self.function_calling_identifier,
                "description": description,
                "parameters": {
                    "type": "object",
                    "properties": {"inquiry_type": inquiry_type},
                    "required": ["inquiry_type"],
                },
            },
        }

    @classmethod
    def find_inquiry_value(cls, data: SmarterDictType, inquiry_type: str) -> tuple[bool, Any]:
        """
        Find the value of an inquiry type in the static data.

        Keys at the current level take precedence, after which nested dicts are searched
        depth-first. This mirrors how :attr:`inquiry_types` are collected, so that every
        advertised inquiry type can be resolved.

        :param data: The static data.
        :type data: SmarterDictType
        :param inquiry_type: The inquiry type to find.
        :type inquiry_type: str
        :return: A tuple of (found, value). ``found`` distinguishes a missing inquiry type from one whose value is ``None``.
        :rtype: tuple[bool, Any]

        **Example:**

        .. code-block:: python

            StaticPlugin.find_inquiry_value({"hours": {"weekdays": "9am - 5pm"}}, "weekdays")
            # (True, '9am - 5pm')
        """
        if inquiry_type in data:
            return True, data[inquiry_type]
        for value in data.values():
            if isinstance(value, dict):
                found, nested_value = cls.find_inquiry_value(value, inquiry_type)
                if found:
                    return True, nested_value
        return False, None

    def _inquiry_type(self, function_args: Union[SmarterDictType, str, None]) -> str:
        """
        Return the ``inquiry_type`` argument of a tool call, for :meth:`tool_call_fetch_plugin_response`.

        :param function_args: The function arguments, as a dict or as the JSON string sent by OpenAI.
        :return: The inquiry type.
        :raises SmarterPluginError: If the arguments are not valid JSON, not a dict, or have no
            ``inquiry_type`` string.
        """
        if isinstance(function_args, str):
            try:
                function_args = json.loads(function_args) if function_args.strip() else {}
            except json.JSONDecodeError as e:
                raise SmarterPluginError(
                    f"Plugin {self.name} function_args is not a valid JSON string: {e}.",
                ) from e
        function_args = function_args or {}
        if not isinstance(function_args, dict):
            raise SmarterPluginError(
                f"Plugin {self.name} function_args must be a dict or a JSON string, got {type(function_args)}.",
            )

        inquiry_type = function_args.get("inquiry_type")
        if not isinstance(inquiry_type, str):
            raise SmarterPluginError(
                f"Plugin {self.name} invalid inquiry_type. Expected a string, got {type(inquiry_type)}.",
            )
        return inquiry_type
