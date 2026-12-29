"""
How an ApiPlugin builds one HTTP request from its manifest, the LLM's arguments and the signed-in user.

The LLM never decides whose data is asked for: ``{smarter_user_id}``, the signed-in user's id, is replaced only in the
values of the manifest.
"""

import re
from typing import Optional, Union
from urllib.parse import quote

from smarter.apps.backoffice.llmtool.end_user import (
    USER_ID_PARAMETER,
    USER_ID_PLACEHOLDER,
    header_value,
    mentions_user_id,
    path_segment,
    with_user_id,
)
from smarter.common.const import SmarterHttpMethods
from smarter.lib import json
from smarter.lib.typing import SmarterDictType, required

from .common import SmarterApiPluginError
from .records import ApiPluginRecords
from .request import ApiPluginRequest, merge_arguments


class ApiPluginResolution(ApiPluginRecords):
    """
    The part of an ApiPlugin that builds the HTTP request of a tool call.

    :meth:`resolved_request` returns the request. It fills in the endpoint's placeholders, and adds the arguments to the
    url's parameters or the body.
    """

    @property
    def uses_end_user(self) -> bool:
        """
        Return whether any part of the request contains ``{smarter_user_id}``.

        See :mod:`smarter.apps.backoffice.llmtool.end_user`.
        """
        data = self.plugin_data
        if not data:
            return False
        return any(mentions_user_id(part) for part in (data.endpoint, data.url_params, data.headers, data.body))

    def permitted_arguments(self, arguments: SmarterDictType) -> SmarterDictType:
        """
        Return the LLM's arguments that the request may contain.

        A plugin that asks for the signed-in user's own data ignores any argument that its manifest doesn't declare,
        which could name somebody else. Any other plugin sends them all.

        :param arguments: The LLM's arguments.
        :returns: The permitted arguments.
        """
        if not self.uses_end_user:
            return arguments
        parameters = self.plugin_data.parameters if self.plugin_data else None
        declared = (parameters or {}).get("properties") or {}
        return {name: value for name, value in arguments.items() if name in declared}

    def resolved_endpoint(self, arguments: SmarterDictType, user_id: Optional[str]) -> tuple[str, set[str]]:
        """
        Replace the placeholders of the endpoint, e.g. ``/v1/weather/{location}/``.

        :param arguments: The LLM's arguments.
        :param user_id: The signed-in user's id, or None to leave ``{smarter_user_id}`` as it is.
        :returns: The endpoint, and the names of the arguments that it used.
        :raises SmarterApiPluginError: If the endpoint isn't a string, an argument is missing, or the user's id can't be
            part of a path.
        """
        endpoint = self.plugin_data.endpoint if self.plugin_data else None
        if not isinstance(endpoint, str):
            raise SmarterApiPluginError(
                f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} endpoint must be a string."
            )
        used: set[str] = set()

        def replacement(match: re.Match[str]) -> str:
            """
            Return the value of one placeholder, quoted for a url's path, and record that its argument is used.

            :param match: The match of a placeholder, whose first group is its name.
            :returns: The value. The user's id is a placeholder of its own if there is no user.
            :raises SmarterApiPluginError: If the arguments have no value for the placeholder.
            """
            name = match.group(1)
            if name == USER_ID_PARAMETER:
                return USER_ID_PLACEHOLDER if user_id is None else path_segment(user_id)
            if name not in arguments:
                raise SmarterApiPluginError(
                    f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} missing a value for endpoint placeholder '{name}'."
                )
            used.add(name)
            return quote(str(arguments[name]), safe="")

        try:
            # \{(\w+)\} means "a name of letters, digits and underscores, in braces". group(1) is the name.
            resolved = re.sub(r"\{(\w+)\}", replacement, endpoint)
        except ValueError as e:
            raise SmarterApiPluginError(f"{self.name}: {e}") from e
        return resolved, used

    def resolved_request(self, arguments: SmarterDictType, user_id: Optional[str]) -> ApiPluginRequest:
        """
        Build the request from the manifest, the LLM's arguments and the signed-in user's id.

        :param arguments: The LLM's arguments.
        :param user_id: The user's id, for every ``{smarter_user_id}`` of the manifest, or None to leave it as it is,
            for a request that is logged or is part of a cache key. The LLM's arguments are never searched for it.
        :returns: The request.
        :raises SmarterApiPluginError: If the endpoint can't be resolved.
        """
        data = required(self.plugin_data, "plugin_data")
        arguments = self.permitted_arguments(arguments)
        endpoint, used = self.resolved_endpoint(arguments, user_id)
        arguments = {name: value for name, value in arguments.items() if name not in used}

        method = (data.method or SmarterHttpMethods.GET).upper()
        headers = {str(header["name"]): str(header["value"]) for header in data.headers or []}
        url_params = {str(url_param["key"]): url_param["value"] for url_param in data.url_params or []}
        body = data.body

        has_body = method in (SmarterHttpMethods.POST, SmarterHttpMethods.PUT, SmarterHttpMethods.PATCH)
        if has_body and isinstance(body, (dict, type(None))):
            body_arguments, url_arguments = arguments, {}
        else:
            body_arguments, url_arguments = {}, arguments

        # each static value is compared with the arguments before its {smarter_user_id} is replaced.
        merged_url_params = merge_arguments(url_params, url_arguments)
        if body_arguments or isinstance(body, dict):
            body = merge_arguments(body or {}, body_arguments)
        if user_id is not None:
            headers = with_user_id(headers, user_id, encode=header_value)
            merged_url_params = self.with_static_user_id(merged_url_params, url_params, user_id)
            if isinstance(body, dict):
                body = self.with_static_user_id(body, data.body or {}, user_id)
            else:
                body = with_user_id(body, user_id)
        return ApiPluginRequest(
            method=method, endpoint=endpoint, url_params=merged_url_params, headers=headers, body=body
        )

    @staticmethod
    def with_static_user_id(merged: SmarterDictType, static: SmarterDictType, user_id: str) -> SmarterDictType:
        """
        Replace ``{smarter_user_id}`` in the values that come from the manifest, and in no argument of the LLM's.

        :param merged: The static values and the LLM's arguments, from :func:`merge_arguments`.
        :param static: The static values.
        :param user_id: The user's id.
        :returns: A new dict.
        """
        resolved = dict(merged)
        for name, value in static.items():
            if mentions_user_id(value):
                resolved[name] = with_user_id(value, user_id)
        return resolved

    def _merged_function_args(self, function_args: Union[SmarterDictType, list, str, None]) -> SmarterDictType:
        """
        Combine a tool call's arguments into a single dictionary, for :meth:`tool_call_fetch_plugin_response`.

        Arguments with a ``null`` value are omitted, since these are optional parameters for
        which the LLM did not provide a value.

        :param function_args: The arguments, as a dict, a list of dicts, or a JSON string of either.
        :returns: The arguments, by name.
        :raises SmarterApiPluginError: If the arguments are not valid JSON, nor a dict or a list of dicts.
        """
        function_args = function_args or []
        if isinstance(function_args, str):
            try:
                function_args = json.loads(function_args)
            except json.JSONDecodeError as e:
                raise SmarterApiPluginError(
                    f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} function_args is not a valid JSON string. Error: {e}"
                ) from e
        if isinstance(function_args, dict):
            function_args = [function_args]

        if not isinstance(function_args, list):
            raise SmarterApiPluginError(
                f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} function_args must be a dict or a JSON string."
            )

        params: SmarterDictType = {}
        for d in function_args:
            if not isinstance(d, dict):
                raise SmarterApiPluginError(
                    f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} function_args must be a list of dictionaries."
                )
            params.update(d)
        params = {key: value for key, value in params.items() if value is not None}
        return params
