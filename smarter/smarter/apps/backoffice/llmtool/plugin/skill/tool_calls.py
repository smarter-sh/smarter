"""
A SkillPlugin's tool calls.

A call returns the skill's instructions, or, with ``resource``, one of its bundled files.
"""

from typing import Union

from smarter.apps.backoffice.llmtool.plugin.request import (
    SKILL_PLUGIN_REQUEST_SIGNALS,
    PluginRequest,
)
from smarter.apps.backoffice.llmtool.signals import plugin_called, plugin_responded
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json
from smarter.lib.typing import SmarterDictType

from .common import RESOURCE_PARAMETER, SmarterSkillPluginError
from .records import SkillPluginRecords


class SkillPluginToolCalls(SkillPluginRecords):
    """
    The part of a SkillPlugin that answers the LLM's tool calls.

    Each call sends the signals of :mod:`smarter.apps.backoffice.llmtool.signals.skill`.
    """

    def tool_call_fetch_plugin_response(
        self, function_args: Union[SmarterDictType, str, None]
    ) -> Union[SmarterDictType, list, str]:
        """
        Return the skill's instructions, or one of its bundled files, in response to a tool call.

        Invoked without arguments, the tool returns the skill's instructions, along with the
        paths of its bundled files. Invoked with ``resource`` set to one of those paths, it
        returns that file. See :meth:`PluginDataSkill.sanitized_return_data`.

        **Example tool call payload:**

        .. code-block:: python

            "tool_calls": [
                {
                    "id": "call_1Ucn2R5WmBh7TtoE197SsP3p",
                    "function": {
                        "arguments": "{\\"resource\\":\\"assets/template.md\\"}",  # these are the function_args
                        "name": "smarter_plugin_0000004468"
                    },
                    "type": "function"
                }
            ]

        :param function_args: The function arguments, as a dict or as the JSON string sent by OpenAI.
        :returns: The skill's instructions, or the bundled file.
        :raises SmarterSkillPluginError: If the arguments are malformed, the plugin is not ready or
            lacks data, or the requested resource does not exist.

        Sends the SkillPlugin request lifecycle signals, from ``skill_plugin_request_started`` to
        ``skill_plugin_request_completed``. See :py:mod:`smarter.apps.backoffice.llmtool.plugin.request`.
        """
        with PluginRequest(
            SKILL_PLUGIN_REQUEST_SIGNALS, sender=self.__class__, plugin=self, function_args=function_args
        ) as plugin_request:
            if isinstance(function_args, str):
                try:
                    function_args = json.loads(function_args) if function_args.strip() else {}
                except json.JSONDecodeError as e:
                    raise SmarterSkillPluginError(
                        f"Plugin {self.name} function_args is not a valid JSON string: {e}.",
                    ) from e
            function_args = function_args or {}
            if not isinstance(function_args, dict):
                raise SmarterSkillPluginError(
                    f"Plugin {self.name} function_args must be a dict or a JSON string, got {type(function_args)}.",
                )
            resource = function_args.get(RESOURCE_PARAMETER)
            if resource is not None and not isinstance(resource, str):
                raise SmarterSkillPluginError(
                    f"Plugin {self.name} invalid {RESOURCE_PARAMETER}. Expected a string, got {type(resource)}.",
                )

            if not self.ready:
                raise SmarterSkillPluginError(
                    f"Plugin {self.name} is not in a ready state.",
                )
            if not self.plugin_data:
                raise SmarterSkillPluginError(
                    f"Plugin {self.name} is not ready. Plugin data is not available.",
                )

            plugin_called.send(
                sender=self.tool_call_fetch_plugin_response,
                plugin=self,
                inquiry_type=resource,
            )
            try:
                retval = self.plugin_data.sanitized_return_data({RESOURCE_PARAMETER: resource} if resource else None)
            except SmarterValueError as e:
                raise SmarterSkillPluginError(f"Plugin {self.name}: {e}") from e

            plugin_request.responded(response=retval, resource=resource)
            plugin_responded.send(
                sender=self.tool_call_fetch_plugin_response,
                plugin=self,
                inquiry_type=resource,
                response=retval,
            )
            return retval
