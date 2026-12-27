"""
An ImageSearchPlugin's tool calls.

A call searches for images, and returns their urls.
"""

from typing import Union

from smarter.apps.backoffice.llmtool.plugin.request import (
    IMAGE_SEARCH_PLUGIN_REQUEST_SIGNALS,
    PluginRequest,
)
from smarter.apps.backoffice.llmtool.signals import plugin_called, plugin_responded
from smarter.lib import json, logging
from smarter.lib.typing import SmarterDictType

from .common import LLM_SEARCH_PARAMS, SmarterImageSearchPluginError, should_log
from .search import ImageSearchPluginSearch

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class ImageSearchPluginToolCalls(ImageSearchPluginSearch):
    """
    The part of an ImageSearchPlugin that answers the LLM's tool calls.

    Each call sends the signals of :mod:`smarter.apps.backoffice.llmtool.signals.image_search`.
    """

    def tool_call_fetch_plugin_response(
        self, function_args: Union[SmarterDictType, str, None]
    ) -> Union[SmarterDictType, list, str]:
        """
        Search for images in response to a tool call.

        **Example tool call payload:**

        .. code-block:: python

            "arguments": "{\\"query\\": \\"bald eagle\\", \\"count\\": 3}"
            "arguments": "{\\"query\\": \\"tour de france\\", \\"country\\": \\"fr\\", \\"search_lang\\": \\"fr\\"}"

        **Example response:**

        .. code-block:: python

            ["https://upload.wikimedia.org/wikipedia/commons/1/1a/bald-eagle.jpg", "https://..."]

        :param function_args: The function arguments, as a dict or as the JSON string sent by OpenAI.
        :returns: A list of https image urls. Empty if the arguments are invalid, no images were
            found, the api key is missing, or the search failed.
        :raises SmarterImageSearchPluginError: If the plugin is not ready, or has no data.

        Sends the ImageSearchPlugin request lifecycle signals, from
        ``image_search_plugin_request_started`` to ``image_search_plugin_request_completed``. See
        :py:mod:`smarter.apps.backoffice.llmtool.plugin.request`.
        """
        with PluginRequest(
            IMAGE_SEARCH_PLUGIN_REQUEST_SIGNALS, sender=self.__class__, plugin=self, function_args=function_args
        ) as plugin_request:
            if not self.ready:
                raise SmarterImageSearchPluginError(f"Plugin {self.name} is not in a ready state.")
            if not self.plugin_data:
                raise SmarterImageSearchPluginError(f"Plugin {self.name} is not ready. Plugin data is not available.")

            if isinstance(function_args, str):
                try:
                    function_args = json.loads(function_args) if function_args.strip() else {}
                except json.JSONDecodeError:
                    function_args = {}
            if not isinstance(function_args, dict):
                function_args = {}
            query = function_args.get("query")
            if not isinstance(query, str) or not query.strip():
                logger.warning("query is missing.")
                plugin_request.failed(error="the query is missing.")
                return []

            plugin_called.send(sender=self.tool_call_fetch_plugin_response, plugin=self, inquiry_type="search")
            llm_params = {key: function_args.get(key) for key in LLM_SEARCH_PARAMS if key in function_args}
            retval = self.search(
                query, count=function_args.get("count"), llm_params=llm_params, plugin_request=plugin_request
            )
            plugin_responded.send(
                sender=self.tool_call_fetch_plugin_response, plugin=self, inquiry_type="search", response=retval
            )
            if not plugin_request.has_failed:
                plugin_request.responded(response=retval, cached=plugin_request.cached, query=query)
            return retval
