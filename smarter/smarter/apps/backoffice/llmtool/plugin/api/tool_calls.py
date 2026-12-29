"""
An ApiPlugin's tool calls.

A call sends the request to the remote api, through the plugin's ApiConnection. The response to a GET is cached for
:attr:`~smarter.apps.backoffice.llmtool.const.PluginCacheTtl.API` seconds.
"""

from http import HTTPStatus
from typing import Any, Optional, Union

from cache_results import cache_results

from smarter.apps.backoffice.connection.models import ApiConnection
from smarter.apps.backoffice.llmtool.const import PluginCacheTtl
from smarter.apps.backoffice.llmtool.plugin.request import (
    API_PLUGIN_REQUEST_SIGNALS,
    PluginRequest,
)
from smarter.common.const import SmarterHttpMethods
from smarter.lib import json, logging
from smarter.lib.typing import SmarterDictType

from .common import MAX_API_RESULTS, SmarterApiPluginError, should_log
from .resolution import ApiPluginResolution

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class ApiPluginToolCalls(ApiPluginResolution):
    """
    The part of an ApiPlugin that answers the LLM's tool calls.

    Each call sends the signals of :mod:`smarter.apps.backoffice.llmtool.signals.api`.
    """

    # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    def tool_call_fetch_plugin_response(
        self, function_args: Union[SmarterDictType, list, str, None]
    ) -> Optional[Union[SmarterDictType, list, str]]:
        r"""
        Send the request of a tool call to the REST api, and return its response.

        The arguments can be the JSON text of the LLM's tool call:

        .. code-block:: python

            "tool_calls": [
                {
                    "id": "call_1Ucn2R5WmBh7TtoE197SsP3p",
                    "type": "function",
                    "function": {
                        "name": "smarter_plugin_0000004468",
                        "arguments": "{\"description\":\"Python\",\"max_cost\":\"500.00\"}",
                    },
                }
            ]

        Those that the endpoint names are put in its path. The others are the url's parameters of a ``GET`` or
        ``DELETE``, or fields of the body of a ``POST``, ``PUT`` or ``PATCH``, unless the static body isn't an object.
        Those that are null are left out. The example manifest's request is then:

        .. code-block:: text

            GET {base_url}/api/v1/demos/stackademy/course-catalogue/?max_cost=500.00&description=Python

        The signals of :mod:`smarter.apps.backoffice.llmtool.signals.api` are sent, from ``api_plugin_request_started``
        to ``api_plugin_request_completed``.

        :param function_args: The tool call's arguments, as a dict, a list or JSON text.
        :returns: The response's JSON, or an empty string if the request failed, or returned nothing.
        :raises SmarterApiPluginError: If the plugin has no data or no ApiConnection, the arguments are malformed, or
            one that the endpoint needs is missing.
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
            # the request, and the same request without the user's id, for the signals and the cache key.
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
                "sending the %s request of plugin %s.",
                method,
                self.name,
            )

            # whether the response came from the remote API, rather than from the cache.
            executed: list[bool] = []

            def execute_request() -> Union[SmarterDictType, list[Any]]:
                """
                Send the request to the REST api, and signal whether it accepted the credentials.

                :returns: The response's JSON.
                :raises SmarterApiPluginError: If the request fails. It raises, rather than returns, so that a failure
                    is never cached.
                """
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
                        f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} API request failed: {method}"
                    )
                return retval

            @cache_results(timeout=PluginCacheTtl.API)
            def get_cached_api_response(
                connection_id: int, method: str, endpoint: str, request_json: str, user_key: str
            ) -> Union[SmarterDictType, list[Any]]:
                """
                Send a ``GET`` request to the REST api.

                The response is cached, by everything that can change it.

                :param connection_id: The id of the ApiConnection.
                :param method: The HTTP method.
                :param endpoint: The endpoint, with a placeholder instead of the user's id.
                :param request_json: The query parameters, headers and row limit, as JSON.
                :param user_key: The key of the user whose id the request contains, or an empty string.
                :returns: The response's JSON.
                :raises SmarterApiPluginError: If the request fails.
                """
                retval = execute_request()
                logger.debug(
                    "fetched and cached the response to the %s request of plugin %s.",
                    method,
                    self.name,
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
