"""An ApiPlugin's tool calls: the request to the remote API, and its cached response."""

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
    """An ApiPlugin's tool calls: the request to the remote API, and its cached response."""

    # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    def tool_call_fetch_plugin_response(
        self, function_args: Union[SmarterDictType, list, str, None]
    ) -> Optional[Union[SmarterDictType, list, str]]:
        """
        Fetch information from a Plugin object in response to an OpenAI API tool call.

        This method processes the arguments received from an OpenAI function call,
        builds an HTTP request from the plugin's API data, sends it to the remote
        REST API server via the plugin's :py:class:`smarter.apps.backoffice.connection.models.ApiConnection`,
        and returns the JSON response.

        Arguments are mapped onto the request as follows:

        1. Arguments whose names match a ``{placeholder}`` in the endpoint are URL encoded and
           interpolated into the endpoint path, e.g. ``/v1/weather/{location}/``.
        2. For ``GET`` and ``DELETE`` requests, all remaining arguments are appended to the static
           ``urlParams`` as URL query string parameters.
        3. For ``POST``, ``PUT`` and ``PATCH`` requests, all remaining arguments are merged into the
           static JSON ``body``, provided that the body is a JSON object. Otherwise they are sent
           as URL query string parameters.

        Arguments with a ``null`` value are omitted, since these are optional parameters for
        which the LLM did not provide a value. Static ``headers`` from the manifest are sent
        with every request, and authentication headers are added by the connection.

        See the OpenAI documentation:
        https://platform.openai.com/docs/assistants/tools/function-calling/quickstart

        **Example tool call payload:**

        .. code-block:: python

            "tool_calls": [
                {
                    "id": "call_1Ucn2R5WmBh7TtoE197SsP3p",
                    "function": {
                        "arguments": "{\"description\":\"Python\",\"max_cost\":\"500.00\"}",  # these are the function_args
                        "name": "smarter_plugin_0000004468"
                    },
                    "type": "function"
                }
            ]

        **Resulting HTTP request, for the example manifest:**

        .. code-block:: text

            GET {base_url}/api/v1/demos/stackademy/course-catalogue/?max_cost=500.00&description=Python

        :param function_args: Arguments for the function call, as a dict, list, or JSON string.
        :return: The JSON response of the API request as a dict or list, or an empty string if the request failed or returned no results.
        :raises SmarterApiPluginError: If plugin data or API connection is invalid, arguments are malformed, or a required endpoint placeholder is missing.

        Sends the ApiPlugin request lifecycle signals, from ``api_plugin_request_started`` to
        ``api_plugin_request_completed``. See :py:mod:`smarter.apps.backoffice.llmtool.plugin.request`.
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
            # the request, and the same request without the user's id, for the logs and the cache key.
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
                "sending remote API request: %s %s params=%s",
                method,
                endpoint,
                loggable.url_params,
            )

            # whether the response came from the remote API, rather than from the cache.
            executed: list[bool] = []

            def execute_request() -> Union[SmarterDictType, list[Any]]:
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
                        f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} API request failed: {method} {endpoint}"
                    )
                return retval

            @cache_results(timeout=PluginCacheTtl.API)
            def get_cached_api_response(
                connection_id: int, method: str, endpoint: str, request_json: str, user_key: str
            ) -> Union[SmarterDictType, list[Any]]:
                retval = execute_request()
                logger.debug(
                    "fetched and cached API response for request: %s %s",
                    method,
                    endpoint,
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
