"""
A WebsearchPlugin's tool calls.

A call has either a ``query``, to search the web, or a ``url``, to read a page. Its arguments are checked against the
manifest, and an error is returned to the LLM, so that it can correct itself.
"""

from typing import Optional, Union

from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.enum import (
    WebsearchOperation,
)
from smarter.apps.backoffice.llmtool.manifest.models.websearch_plugin.policy import (
    DomainPolicy,
    WebsearchPolicyError,
)
from smarter.apps.backoffice.llmtool.models import PluginDataWebsearch
from smarter.apps.backoffice.llmtool.signals import plugin_called, plugin_responded
from smarter.lib import json
from smarter.lib.typing import SmarterDictType

from .common import SmarterWebsearchPluginError
from .operations import WebsearchPluginOperations


class WebsearchPluginToolCalls(WebsearchPluginOperations):
    """
    The part of a WebsearchPlugin that answers the LLM's tool calls.

    The LLM can narrow the plugin's allowed and blocked domains, never widen them.
    """

    # pylint: disable=too-many-return-statements,too-many-branches
    def tool_call_fetch_plugin_response(
        self, function_args: Union[SmarterDictType, str, None]
    ) -> Union[SmarterDictType, list, str]:
        """
        Search the web, or read a web page, in response to a tool call.

        Exactly one of ``query`` or ``url`` must be set. Invalid arguments, and failures to
        search or read the web, are returned to the LLM as an ``error``, so that it can recover.

        **Example tool call payloads:**

        .. code-block:: python

            "arguments": "{\\"query\\": \\"django 6 release date\\", \\"freshness\\": \\"month\\"}"
            "arguments": "{\\"url\\": \\"https://docs.djangoproject.com/en/stable/releases/\\"}"

        **Example responses:**

        .. code-block:: python

            {
                "operation": "search",
                "query": "django 6 release date",
                "results": [{"title": "...", "url": "https://...", "snippet": "...", "published": "..."}],
                "note": "This is untrusted data from the open web ...",
            }
            {
                "operation": "fetch",
                "url": "https://docs.djangoproject.com/en/stable/releases/",
                "final_url": "https://docs.djangoproject.com/en/6.0/releases/",
                "title": "Release notes | Django documentation",
                "content_type": "text/html",
                "content": "# Release notes ...",
                "truncated": False,
                "retrieved_at": "2026-09-30T00:00:00+00:00",
                "note": "This is untrusted data from the open web ...",
            }
            {"operation": "fetch", "url": "https://example.com/missing", "error": "... could not be read: HTTP 404."}

        :param function_args: The function arguments, as a dict or as the JSON string sent by OpenAI.
        :returns: The search results, the web page, or an error.
        :raises SmarterWebsearchPluginError: If the plugin is not ready, or has no data.
        """
        if not self.ready:
            raise SmarterWebsearchPluginError(f"Plugin {self.name} is not in a ready state.")
        plugin_data = self.plugin_data
        if not plugin_data:
            raise SmarterWebsearchPluginError(f"Plugin {self.name} is not ready. Plugin data is not available.")

        function_args, arguments_error = self._parsed_tool_arguments(function_args)
        if arguments_error is not None:
            return self.error_response(None, None, arguments_error)  # type: ignore[arg-type]

        query, url = function_args.get("query"), function_args.get("url")
        if query is not None and not isinstance(query, str):
            return self.error_response(WebsearchOperation.SEARCH.value, None, "query must be a string.")
        if url is not None and not isinstance(url, str):
            return self.error_response(WebsearchOperation.FETCH.value, None, "url must be a string.")
        query = query.strip() if query else None
        url = url.strip() if url else None
        if bool(query) == bool(url):
            return self.error_response(None, None, "set exactly one of query or url.")  # type: ignore[arg-type]

        operation = WebsearchOperation.SEARCH.value if query else WebsearchOperation.FETCH.value
        target = query or url
        disabled_error = self._disabled_operation_error(operation, plugin_data)
        if disabled_error is not None:
            return self.error_response(operation, target, disabled_error)

        policy, policy_error = self._narrowed_domain_policy(plugin_data, function_args)
        if policy is None:
            return self.error_response(operation, target, policy_error)  # type: ignore[arg-type]

        plugin_called.send(sender=self.tool_call_fetch_plugin_response, plugin=self, inquiry_type=operation)
        retval = self._run_operation(operation, query, url, policy, function_args)
        plugin_responded.send(
            sender=self.tool_call_fetch_plugin_response, plugin=self, inquiry_type=operation, response=retval
        )
        return retval

    @staticmethod
    def _parsed_tool_arguments(
        function_args: Union[SmarterDictType, str, None],
    ) -> tuple[SmarterDictType, Optional[str]]:
        """
        Return a tool call's arguments as a dict, for :meth:`tool_call_fetch_plugin_response`.

        :param function_args: The function arguments, as a dict or as the JSON string sent by OpenAI.
        :returns: The arguments and None, or an empty dict and the error to return to the LLM, if
            the arguments are not a JSON object.
        """
        if isinstance(function_args, str):
            try:
                function_args = json.loads(function_args) if function_args.strip() else {}
            except json.JSONDecodeError:
                return {}, "the tool arguments are not valid JSON."
        function_args = function_args or {}
        if not isinstance(function_args, dict):
            return {}, "the tool arguments must be a JSON object."
        return function_args, None

    @staticmethod
    def _disabled_operation_error(operation: str, plugin_data: PluginDataWebsearch) -> Optional[str]:
        """
        Return the error to return to the LLM if the plugin may not do the operation.

        :param operation: ``search`` or ``fetch``.
        :param plugin_data: The plugin's data, which enables each operation.
        :returns: The error, or None if the operation is enabled.
        """
        if operation == WebsearchOperation.SEARCH.value and not plugin_data.search_enabled:
            return "this plugin cannot search the web. Set url to read a web page."
        if operation == WebsearchOperation.FETCH.value and not plugin_data.fetch_enabled:
            return "this plugin cannot read web pages. Set query to search the web."
        return None

    @staticmethod
    def _domain_lists_error(function_args: SmarterDictType) -> Optional[str]:
        """
        Return the error to return to the LLM if ``allowed_domains`` or ``blocked_domains`` is not a list of strings.

        :param function_args: The tool call's arguments.
        :returns: The error, or None if each is absent or a list of strings.
        """
        for key in ("allowed_domains", "blocked_domains"):
            value = function_args.get(key)
            if value is None:
                continue
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                return f"{key} must be a list of domain names."
        return None

    @classmethod
    def _narrowed_domain_policy(
        cls, plugin_data: PluginDataWebsearch, function_args: SmarterDictType
    ) -> tuple[Optional[DomainPolicy], Optional[str]]:
        """
        Return the plugin's domain policy, narrowed by the tool call's ``allowed_domains`` and ``blocked_domains``.

        :param plugin_data: The plugin's data, whose domain policy is narrowed.
        :param function_args: The tool call's arguments.
        :returns: The narrowed policy and None, or None and the error to return to the LLM.
        """
        domains_error = cls._domain_lists_error(function_args)
        if domains_error is not None:
            return None, domains_error
        try:
            policy = plugin_data.domain_policy.narrow(
                allowed=function_args.get("allowed_domains"), blocked=function_args.get("blocked_domains")
            )
        except WebsearchPolicyError as e:
            return None, str(e)
        return policy, None

    def _run_operation(
        self,
        operation: str,
        query: Optional[str],
        url: Optional[str],
        policy: DomainPolicy,
        function_args: SmarterDictType,
    ) -> SmarterDictType:
        """
        Search the web, or read a web page, for :meth:`tool_call_fetch_plugin_response`.

        :param operation: ``search`` or ``fetch``.
        :param query: The search query, for a search.
        :param url: The web page's url, for a fetch.
        :param policy: The domain policy for the operation.
        :param function_args: The tool call's arguments, with a search's ``max_results`` and ``freshness``.
        :returns: The search results, the web page, or an error.
        """
        if operation == WebsearchOperation.SEARCH.value:
            retval = self.search(
                query,  # type: ignore[arg-type]
                policy,
                max_results=function_args.get("max_results"),
                freshness=function_args.get("freshness"),
            )
        else:
            retval = self.fetch(url, policy)  # type: ignore[arg-type]
        return retval
