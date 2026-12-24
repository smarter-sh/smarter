"""A SkillPlugin's tool definition: the skill's description, and the bundled files the LLM may ask for."""

from typing import Optional

from smarter.lib.typing import SmarterDictType

from .common import RESOURCE_PARAMETER
from .records import SkillPluginRecords


class SkillPluginTool(SkillPluginRecords):
    """A SkillPlugin's tool definition: the skill's description, and the bundled files the LLM may ask for."""

    @property
    def custom_tool(self) -> Optional[SmarterDictType]:  # type: ignore[override]
        """
        Return the plugin tool definition for OpenAI function calling.

        The tool description is the skill's ``description``. If the skill bundles files, the
        tool takes an optional ``resource`` parameter, whose ``enum`` is the paths of the
        bundled files, so that the LLM can read them on demand.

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
                    "description": "Turns raw meeting transcripts into structured meeting notes ...",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "resource": {
                                "type": "string",
                                "description": "Optional. The path of a bundled file to read ...",
                                "enum": ["assets/template.md"],
                            },
                        },
                        "required": [],
                    },
                },
            }
        """
        if not self.ready or not self.plugin_data:
            return None
        properties: SmarterDictType = {}
        if self.plugin_data.resource_paths:
            properties[RESOURCE_PARAMETER] = {
                "type": "string",
                "description": (
                    "Optional. The path of one of the skill's bundled files to read, as the skill's "
                    "instructions refer to it. Omit this to load the skill's instructions."
                ),
                "enum": self.plugin_data.resource_paths,
            }
        return {
            "type": "function",
            "function": {
                "name": self.function_calling_identifier,
                "description": self.plugin_data.description or self.plugin_data.document.description,
                "parameters": {
                    "type": "object",
                    "properties": properties,
                    "required": [],
                },
            },
        }
