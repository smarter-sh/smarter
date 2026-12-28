"""
An ImageSearchPlugin's tool definition, which a prompt sends to the LLM.

It describes what the tool does, and the arguments of a search that the LLM may set.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.manifest.models.image_search_plugin.const import (
    MAX_COUNT,
    MAX_QUERY_LENGTH,
)
from smarter.apps.backoffice.llmtool.manifest.models.image_search_plugin.enum import (
    ImageSearchSafeSearch,
)
from smarter.lib.typing import SmarterDictType

from .records import ImageSearchPluginRecords


class ImageSearchPluginTool(ImageSearchPluginRecords):
    """
    The part of an ImageSearchPlugin that defines its tool.

    It describes what the tool does, and the arguments of a search that the LLM may set.
    """

    @property
    def tool_description(self) -> str:
        """Return the tool description presented to the LLM: what the plugin does, and how to use it."""
        plugin_data = self.plugin_data
        if not plugin_data:
            return ""
        sentences = [plugin_data.description.strip()] if plugin_data.description else []
        sentences.append(
            "Set query to search for images. Returns a JSON list of image urls, which is empty if no images were found."
        )
        if plugin_data.llm_search_params:
            sentences.append(
                "Optionally, set count, country, search_lang, safesearch and spellcheck to tailor the search."
            )
        return " ".join(sentences)

    @property
    def custom_tool(self) -> Optional[SmarterDictType]:  # type: ignore[override]
        """
        Return the plugin tool definition for OpenAI function calling.

        :returns: The tool definition, or ``None`` if the plugin is not ready.

        **Example:**

        .. code-block:: python

            tool = {
                "type": "function",
                "function": {
                    "name": "smarter_plugin_0000000042",
                    "description": "Kid-friendly image search. Set query to search for images ...",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "maxLength": 400, "description": "..."},
                            "count": {"type": "integer", "minimum": 1, "maximum": 10, "description": "..."},
                        },
                        "required": ["query"],
                    },
                },
            }
        """
        if not self.ready or not self.plugin_data:
            return None
        plugin_data = self.plugin_data
        properties: SmarterDictType = {
            "query": {
                "type": "string",
                "maxLength": MAX_QUERY_LENGTH,
                "description": "The image search query, e.g. 'golden retriever puppy'.",
            },
            "count": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_COUNT if plugin_data.llm_search_params else plugin_data.count,
                "description": f"Optional. The maximum number of images. Defaults to {plugin_data.count}.",
            },
        }
        if plugin_data.llm_search_params:
            properties.update(
                {
                    "country": {
                        "type": "string",
                        "description": (
                            "Optional. Prefer images from this country, a two letter country code, e.g. us, or all. "
                            f"Defaults to {plugin_data.country or 'us'}."
                        ),
                    },
                    "search_lang": {
                        "type": "string",
                        "description": (
                            "Optional. Prefer images from content in this language, e.g. en or pt-br. "
                            f"Defaults to {plugin_data.search_lang or 'en'}."
                        ),
                    },
                    "safesearch": {
                        "type": "string",
                        "enum": ImageSearchSafeSearch.all(),
                        "description": f"Optional. Adult content filtering. Defaults to {plugin_data.safesearch}.",
                    },
                    "spellcheck": {
                        "type": "boolean",
                        "description": (
                            "Optional. Whether the search engine may correct the spelling of the query. "
                            f"Defaults to {'true' if plugin_data.spellcheck else 'false'}."
                        ),
                    },
                }
            )
        return {
            "type": "function",
            "function": {
                "name": self.function_calling_identifier,
                "description": self.tool_description,
                "parameters": {"type": "object", "properties": properties, "required": ["query"]},
            },
        }
