"""
A SqlPlugin's tool calls.

A call runs the plugin's query, with the LLM's arguments in it, through the plugin's SqlConnection. The rows of a query
that only reads are cached; a statement that changes rows runs once for each call.
"""

import re
from typing import Optional, Union

from cache_results import cache_results

from smarter.apps.backoffice.connection.models import SqlConnection
from smarter.apps.backoffice.llmtool.const import PluginCacheTtl
from smarter.apps.backoffice.llmtool.end_user import mentions_user_id
from smarter.apps.backoffice.llmtool.plugin.request import (
    SQL_PLUGIN_REQUEST_SIGNALS,
    PluginRequest,
)
from smarter.lib import json, logging
from smarter.lib.typing import SmarterDictType

from .common import MAX_SQL_QUERY_LENGTH, SmarterSqlPluginError, should_log
from .interpolation import interpolate
from .records import SqlPluginRecords

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class SqlPluginToolCalls(SqlPluginRecords):
    """
    The part of a SqlPlugin that answers the LLM's tool calls.

    Each call sends the signals of :mod:`smarter.apps.backoffice.llmtool.signals.sql`.
    """

    @property
    def uses_end_user(self) -> bool:
        """
        Return whether the query contains ``{smarter_user_id}``.

        See :mod:`smarter.apps.backoffice.llmtool.end_user`.
        """
        if not self.plugin_data:
            return False
        return mentions_user_id(self.plugin_data.sql_query)

    # pylint: disable=too-many-branches,too-many-statements
    def tool_call_fetch_plugin_response(
        self, function_args: Union[SmarterDictType, list, str, None]
    ) -> Optional[Union[SmarterDictType, list, str]]:
        r"""
        Run the statement of a tool call, and return its result.

        The arguments can be the JSON text of the LLM's tool call:

        .. code-block:: python

            "tool_calls": [
                {
                    "id": "call_1Ucn2R5WmBh7TtoE197SsP3p",
                    "type": "function",
                    "function": {
                        "name": "smarter_plugin_0000004468",
                        "arguments": "{\"description\":\"AI\"}",
                    },
                }
            ]

        They are written into the statement as escaped SQL literals. The signals of
        :mod:`smarter.apps.backoffice.llmtool.signals.sql` are sent, from ``sql_plugin_request_started`` to
        ``sql_plugin_request_completed``.

        :param function_args: The tool call's arguments, as a dict, a list or JSON text.
        :returns: The rows, or what a statement that writes did; an empty string if there are no rows.
        :raises SmarterSqlPluginError: If the plugin has no data or no SqlConnection, or the arguments are malformed.
        """
        with PluginRequest(
            SQL_PLUGIN_REQUEST_SIGNALS, sender=self.__class__, plugin=self, function_args=function_args
        ) as plugin_request:
            logger.debug("called.")

            if not self.plugin_data:
                raise SmarterSqlPluginError(
                    f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} plugin data is not available."
                )
            sql_connection = self.plugin_data.connection
            if not isinstance(sql_connection, SqlConnection):
                raise SmarterSqlPluginError(
                    f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} plugin data SqlConnection is not a valid SqlConnection instance."
                )

            # combine the arguments into a single dictionary
            params = self._merged_function_args(function_args)

            # example sql query:
            # SELECT c.course_code, c.course_name, c.description, prerequisite.course_code AS prerequisite_course_code
            # FROM courses c
            #      LEFT JOIN courses prerequisite ON c.prerequisite_id = prerequisite.course_id
            # WHERE ((description LIKE '%' || {description}) OR ({description} IS NULL))
            #   AND (c.cost <= {max_cost} OR {max_cost} IS NULL)
            # ORDER BY c.prerequisite_id;
            sql = self.plugin_data.sql_query
            if not isinstance(sql, str):
                raise SmarterSqlPluginError(
                    f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} sql_query must be a string."
                )

            # function_args example: [{"description":"AI"}]
            # iterate the list and replace the placeholders in the SQL query
            # for arg in function_args:
            #     if not isinstance(arg, dict):
            #         raise SmarterSqlPluginError(
            #             f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} function_args must be a list of dictionaries."
            #         )
            #     for key, value in arg.items():
            #         if not isinstance(key, str):
            #             raise SmarterSqlPluginError(
            #                 f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} function_args keys must be strings."
            #             )
            #         sql = sql.replace(f"{{{key}}}", str(value))

            # normalize the query template *before* interpolating the arguments, so that
            # the normalization cannot alter the arguments, nor their escaping.
            sql = self._normalized_sql_template(sql)
            user = self.required_end_user()
            user_id = user.user_id if user else None
            backslash_escapes = "mysql" in str(sql_connection.db_engine).lower()
            # what the database runs, and the same query without the user's id, for the signals and the cache key.
            executable_sql = interpolate(sql, params, user_id, backslash_escapes)
            sql = interpolate(sql, params, None, backslash_escapes)

            logger.debug("running the statement of plugin %s.", self.name)

            if self.plugin_data.writes:
                return self._change(plugin_request, sql_connection, executable_sql, sql)

            limit = (
                self.plugin_data.limit
                if self.plugin_data.limit and self.plugin_data.limit < MAX_SQL_QUERY_LENGTH
                else MAX_SQL_QUERY_LENGTH
            )

            # the cache key must include everything that can alter the result,
            # including the connection, since identical sql can run against different databases, and
            # the user whose id the query contains.
            # whether the result came from the database, rather than from the cache.
            executed: list[bool] = []
            # a timeout of 0 stores nothing.
            cache_ttl = PluginCacheTtl.SQL if self.plugin_data.cacheable else 0

            @cache_results(timeout=cache_ttl)
            def get_cached_query_result(connection_id: int, sql: str, limit: int, user_key: str) -> Union[str, bool]:
                """
                Execute the statement, and signal whether the database accepted the credentials.

                The result is cached.

                :param connection_id: The id of the SqlConnection.
                :param sql: The statement, with a placeholder instead of the user's id. The one that is executed is the
                    enclosing ``executable_sql``.
                :param limit: The maximum number of rows.
                :param user_key: The key of the user whose id the statement contains, or an empty string.
                :returns: The rows, as JSON.
                :raises SmarterSqlPluginError: If the query fails. It raises, rather than returns, so that a failure is
                    never cached.
                """
                executed.append(True)
                sql_connection.connected = None
                retval = sql_connection.execute_query(sql=executable_sql, limit=limit)
                self._signal_authentication(plugin_request, sql_connection)
                if retval is False:
                    # execute_query() returns False when the query fails. raise rather than
                    # return so that failed queries are never cached. any other unexpected
                    # type is returned, and rejected below, so that it isn't mistaken for a
                    # failed query.
                    raise SmarterSqlPluginError(
                        f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} SQL query failed"
                    )
                logger.debug("fetched and cached the result of plugin %s.", self.name)
                return retval

            try:
                user_key = user.key if user else ""
                retval = get_cached_query_result(sql_connection.pk, sql, limit, user_key)
            except SmarterSqlPluginError as e:
                logger.warning("%s. Returning empty string.", e)
                plugin_request.failed(error=str(e))
                return ""

            response = self._sql_response(plugin_request, retval, executed, sql)
            return response

    def _change(
        self, plugin_request: PluginRequest, sql_connection: SqlConnection, executable_sql: str, sql: str
    ) -> SmarterDictType:
        """
        Run the statement of a plugin that writes, once, and tell the LLM what it did.

        Nothing is cached.

        :param plugin_request: The request's lifecycle, which sends the signals.
        :param sql_connection: The connection.
        :param executable_sql: The statement.
        :param sql: The statement without the user's id, for the signals.
        :returns: ``rowsChanged``, and ``error`` if it failed.
        """
        change = sql_connection.execute_change(executable_sql)
        self._signal_authentication(plugin_request, sql_connection)
        if change.error is None:
            response = change.model_dump(exclude_none=True)
            plugin_request.responded(response=response, cached=False, sql=sql)
            return response
        logger.warning("the statement of plugin %s failed.", self.name)
        plugin_request.failed(error=change.error)
        is_denied = "denied" in change.error
        if is_denied and self.plugin_data and self.plugin_data.database_is_full:
            # a full database's login may not add rows until some are deleted, which MariaDB reports as "command denied".
            change.error = (
                "The database is full. Nothing can be added until its owner deletes some data or raises its limit."
            )
        return change.model_dump()

    def _merged_function_args(self, function_args: Union[SmarterDictType, list, str, None]) -> SmarterDictType:
        """
        Combine a tool call's arguments into a single dictionary, for :meth:`tool_call_fetch_plugin_response`.

        :param function_args: The arguments, as a dict, a list of dicts, or a JSON string of either.
        :returns: The arguments, by name.
        :raises SmarterSqlPluginError: If the arguments are not valid JSON, nor a dict or a list of dicts.
        """
        function_args = function_args or []
        if isinstance(function_args, str):
            try:
                function_args = json.loads(function_args)
            except json.JSONDecodeError as e:
                raise SmarterSqlPluginError(
                    f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} function_args is not a valid JSON string. Error: {e}"
                ) from e
        if isinstance(function_args, dict):
            function_args = [function_args]

        if not isinstance(function_args, list):
            raise SmarterSqlPluginError(
                f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} function_args must be a dict or a JSON string."
            )

        params: SmarterDictType = {}
        for d in function_args:
            if not isinstance(d, dict):
                raise SmarterSqlPluginError(
                    f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} function_args must be a list of dictionaries."
                )
            params.update(d)
        return params

    @staticmethod
    def _normalized_sql_template(sql: str) -> str:
        """
        Return the plugin's query template on one line, ending in a semicolon.

        :param sql: The query template, with ``{placeholder}`` for each argument.
        :returns: The template, stripped, with its newlines replaced by spaces, its backslash escapes
            removed, and a ``;`` at the end.
        """
        sql = sql.strip()
        sql = sql.replace("\n", " ")
        # the regular expression \\. matches a backslash and the character after it, e.g. \n
        # in the template's text, and re.sub() removes each such pair.
        sql = re.sub(r"\\.", "", sql)
        if not sql.endswith(";"):
            sql += ";"
        return sql

    @staticmethod
    def _signal_authentication(plugin_request: PluginRequest, sql_connection: SqlConnection) -> None:
        """
        Send the signal of whether the connection could connect to the database.

        :param plugin_request: The request's lifecycle, which sends the signals.
        :param sql_connection: The connection, whose ``connected`` is True, False, or None if it did not try.
        :returns: None
        """
        if sql_connection.connected is True:
            plugin_request.authenticated(connection=sql_connection.name)
        elif sql_connection.connected is False:
            plugin_request.authentication_failed(
                connection=sql_connection.name, error="could not connect to the database"
            )

    def _sql_response(
        self,
        plugin_request: PluginRequest,
        retval: Union[str, bool],
        executed: list[bool],
        sql: str,
    ) -> Union[SmarterDictType, list, str]:
        """
        Return the query's result to the LLM, and send the ``responded`` signal.

        :param plugin_request: The request's lifecycle, which sends the signal.
        :param retval: The query's result.
        :param executed: Holds ``True`` if the result came from the database, rather than from the cache.
        :param sql: The query, without the user's id.
        :returns: The result, or an empty string if it is empty.
        :raises SmarterSqlPluginError: If the result is not a str, list or dict.
        """
        if not retval:
            logger.warning(
                "SQL query returned no results. Returning empty string.",
            )
            plugin_request.responded(response="", cached=not executed, sql=sql)
            return ""
        if not isinstance(retval, (str, list, dict)):
            raise SmarterSqlPluginError(
                f"{self.formatted_class_name}.tool_call_fetch_plugin_response() error: {self.name} SQL query returned an unexpected type: {type(retval)}. Expected str, list, or dict."
            )
        plugin_request.responded(response=retval, cached=not executed, sql=sql)
        return retval
