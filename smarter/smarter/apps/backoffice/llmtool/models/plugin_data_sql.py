"""
Provides :class:`PluginDataSql`, the query that a SqlPlugin runs.

Its manifest's broker writes it, and the plugin's class, in :mod:`smarter.apps.backoffice.llmtool.plugin`, reads it when
the LLM calls the plugin's tool.
"""

import re
from typing import Optional, Self, Union

from cache_results import cache_results
from django.core.validators import MinValueValidator
from django.db import models
from pydantic import ValidationError

from smarter.apps.backoffice.connection.models import SqlConnection
from smarter.apps.backoffice.llmtool.end_user import USER_ID_PARAMETER
from smarter.apps.backoffice.llmtool.manifest.models.common import TestValue
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .plugin_data_base import PluginDataBase
from .plugin_meta import PluginMeta

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


class PluginDataSql(PluginDataBase):
    """
    The query that a SqlPlugin's tool runs in a database, through a SqlConnection.

    The query may have placeholders, e.g. ``{username}``, for the values of the plugin's ``parameters``, which the LLM
    gives. ``limit`` is the most rows that it returns. ``access`` says whether it only reads, or changes rows.

    A placeholder that isn't a parameter is refused when the plugin is saved.
    """

    # pylint: disable=C0115
    class DataTypes:
        """
        JSON Schema's names of the types that a SqlPlugin's parameter can have.

        They are what OpenAI's function calling accepts.
        """

        STR = "string"
        """Text."""

        NUMBER = "number"
        """A number."""

        INT = "integer"
        """A whole number."""

        BOOL = "boolean"
        """True or false."""

        OBJECT = "object"
        """An object."""

        ARRAY = "array"
        """A list."""

        NULL = "null"
        """No value."""

        @classmethod
        def all(cls) -> list[str]:
            """
            Return every type.

            :returns: The names.
            """
            return [cls.STR, cls.NUMBER, cls.INT, cls.BOOL, cls.OBJECT, cls.ARRAY, cls.NULL]

    class AccessChoices(models.TextChoices):
        """Whether the query reads rows or changes them."""

        READ = "read", "Reads"
        """The query only reads."""

        WRITE = "write", "Changes rows"
        """The query changes rows."""

    connection = models.ForeignKey(SqlConnection, on_delete=models.CASCADE, related_name="plugin_data_sql_connection")
    sql_query = models.TextField(
        help_text="The SQL query that this plugin will execute when invoked by the user prompt.",
    )
    access = models.CharField(
        max_length=8,
        choices=AccessChoices.choices,
        default=AccessChoices.READ,
        help_text="Whether the query reads rows or changes them.",
    )
    limit = models.IntegerField(
        help_text="The maximum number of rows to return from the query.",
        validators=[MinValueValidator(0)],
        blank=True,
        null=True,
    )

    @property
    def writes(self) -> bool:
        """Return whether the query changes rows."""
        return self.access == self.AccessChoices.WRITE

    @property
    def cacheable(self) -> bool:
        """
        Return whether the query's results may be cached.

        They may not be when an app can change the database: a user who books an appointment, then asks for theirs, must
        see it. That is any query of a plugin that writes, and any on the connection of a Database or of a plugin that
        writes.
        """
        if self.writes:
            return False
        if self.connection.databases.exists():
            return False
        writers = PluginDataSql.objects.filter(connection_id=self.connection.pk, access=self.AccessChoices.WRITE)
        return not writers.exists()

    @property
    def database_is_full(self) -> bool:
        """Return whether the connection is that of an app's Database (ADR-054) that has reached its limit."""
        return self.connection.databases.filter(is_full=True).exists()

    def data(self, params: Optional[SmarterDictType] = None) -> SmarterDictType:
        """
        Return the sql plugin's parameters, and its SQL query with the parameters' values in place of its placeholders.

        :param params: The values of the query's parameters, by name.
        :returns: The sql plugin's data.
        """
        return {
            "parameters": self.parameters,
            "sql_query": self.prepare_sql(params=params),
        }

    def are_test_values_pydantic(self) -> bool:
        """
        Return whether ``test_values`` is a list of dicts that each have a ``name`` and a ``value``.

        :returns: True if it is.
        """
        if not isinstance(self.test_values, list):
            return False
        return all(isinstance(tv, dict) and "name" in tv and "value" in tv for tv in self.test_values)  # type: ignore  # pylint: disable=not-an-iterable

    def validate_test_values(self) -> None:
        """
        Check that each test value is an object with a ``name`` and a ``value``.

        .. code-block:: json

            [
                {"name": "username", "value": "admin"},
                {"name": "unit", "value": "Celsius"}
            ]

        :raises SmarterValueError: If one is not, or the test values are not a list.
        """
        if self.test_values is None:
            return None
        if not isinstance(self.test_values, list):
            raise SmarterValueError(f"test_values must be a list of dictionaries but got: {type(self.test_values)}")

        # pylint: disable=E1133
        for test_value in self.test_values:
            try:
                TestValue(**test_value)
            except (ValidationError, SmarterValueError) as e:
                raise SmarterValueError(f"Invalid test value structure: {e}") from e

    def validate_all_placeholders_in_parameters(self) -> None:
        """
        Check that each placeholder of the query is one of its parameters.

        In this query, ``username`` must be one of the ``properties`` of ``parameters``:

        .. code-block:: sql

            SELECT * FROM auth_user WHERE username = '{username}';

        ``{smarter_user_id}`` needs no parameter: Smarter supplies the id of the conversation's signed-in user.

        :raises SmarterValueError: If a placeholder is not a parameter.
        """
        placeholders = re.findall(r"{(.*?)}", self.sql_query) or []
        parameters = self.parameters or {}
        properties = parameters.get("properties", {})
        logger.debug(
            "Validating all placeholders in SQL query parameters: %s\n properties: %s, placeholders: %s",
            self.sql_query,
            properties,
            placeholders,
        )
        for placeholder in placeholders:
            if placeholder == USER_ID_PARAMETER:
                # Smarter itself supplies the id of the chat's signed-in user.
                continue
            if self.parameters is None or placeholder not in properties:
                raise SmarterValueError(f"Placeholder '{placeholder}' is not defined in parameters.")

    def validate(self) -> bool:
        """
        Validate the test values, that each parameter has one, and that each of the query's placeholders is a parameter.

        :returns: True.
        :raises SmarterValueError: If any of them is not valid.
        """
        super().validate()
        self.validate_test_values()
        self.validate_all_parameters_in_test_values()
        self.validate_all_placeholders_in_parameters()

        return True

    def prepare_sql(self, params: Optional[SmarterDictType]) -> str:
        """
        Return the query with its placeholders replaced by values.

        ``{name}`` is replaced by the value of ``name``. The part of the query between ``<name>`` and ``</name>`` is
        kept only if ``name`` has a value, so it can make a condition optional. The limit is appended.

        .. code-block:: sql

            SELECT * FROM users WHERE username = '{username}' <city>AND city = '{city}'</city>

        :param params: The values, by the names of the parameters.
        :returns: The query, on one line.
        """
        params = params or {}
        sql = self.sql_query
        for key, value in params.items():
            placeholder = "{" + key + "}"
            opening_tag = "<" + key + ">"
            closing_tag = "</" + key + ">"
            sql = sql.replace(placeholder, str(value)).replace(opening_tag, "").replace(closing_tag, "")
        if self.limit:
            sql += f" LIMIT {self.limit}"
        sql += ";"

        # Remove remaining tag pairs and any text between them
        sql = re.sub("<[^>]+>.*?</[^>]+>", "", sql)

        # Remove extra blank spaces
        sql = re.sub("\\s+", " ", sql)

        return sql

    def execute_query(self, params: Optional[SmarterDictType]) -> Union[str, bool]:
        """
        Run the query.

        :param params: The values, by the names of the parameters.
        :returns: The rows, as JSON text, or False if the query failed.
        """
        sql = self.prepare_sql(params)
        return self.connection.execute_query(sql, self.limit)

    def test(self) -> Union[str, bool]:
        """
        Run the query with the plugin's test values.

        :returns: The rows, as JSON text, or False if the query failed.
        """
        return self.execute_query(self.test_values)

    def sanitized_return_data(self, params: Optional[SmarterDictType] = None) -> Union[str, bool]:
        """
        Return the plugin's data for the LLM, by running the query.

        :param params: The values, by the names of the parameters.
        :returns: The rows, as JSON text, or False if the query failed.
        """
        logger.info("called with parameters: %s", sorted(params) if params else None)
        return self.execute_query(params)

    def save(self, *args, **kwargs):
        """
        Save the row, once it is valid.

        :param args: Passed on to Django.
        :param kwargs: Passed on to Django.
        :raises SmarterValueError: If a field is not valid.
        """
        self.validate()
        super().save(*args, **kwargs)
        self.get_cached_data_by_plugin(self.plugin, invalidate=True)

    # pylint: disable=W0221
    @classmethod
    def get_cached_object(
        cls,
        *args,
        invalidate: Optional[bool] = False,
        pk: Optional[int] = None,
        plugin: Optional[PluginMeta] = None,
        **kwargs,
    ) -> Optional[Self]:
        """
        Return a ``PluginDataSql``, by its id or its plugin, from the cache if it is there.

        :param args: Passed on to the base class.
        :param invalidate: Clear the cached copy, and read it again.
        :param pk: The row's id.
        :param plugin: The plugin's metadata.
        :param kwargs: Passed on to the base class.
        :returns: The row.
        :raises PluginDataSql.DoesNotExist: If there is no such row.
        """
        # pylint: disable=W0621
        logger.debug(
            "called with pk: %s, plugin: %s",
            pk,
            plugin,
        )

        # mypy types cls.objects inside a nested function as an unbound Self, so
        # the getter reads through the concrete class, and the caller narrows.
        model: type[PluginDataSql] = cls

        @cache_results()
        def _get_model_by_plugin_meta(plugin_id: int) -> Optional["PluginDataSql"]:
            """
            Read the PluginDataSql of a plugin from the database.

            The result is cached, by the plugin's id.

            :param plugin_id: The id of the plugin's PluginMeta.
            :returns: The PluginDataSql, with its plugin.
            :raises DoesNotExist: If the plugin has no PluginDataSql, which isn't cached.
            """
            try:
                logger.debug(
                    "cache miss for plugin_id: %s",
                    plugin_id,
                )
                retval = model.objects.prefetch_related("plugin").get(plugin_id=plugin_id)
                logger.debug(
                    "fetched and cached PluginDataBase for plugin_id: %s",
                    plugin_id,
                )
                return retval
            except cls.DoesNotExist as e:
                logger.warning(
                    "Data not found for plugin_id: %s",
                    plugin_id,
                )
                raise cls.DoesNotExist(f"No {cls.formatted_class_name} found for plugin_id: {plugin_id}") from e

        if invalidate and plugin:
            _get_model_by_plugin_meta.invalidate(plugin.id)  # type: ignore[union-attr]

        retval: Optional[Self] = None
        if pk:
            cached = super().get_cached_object(invalidate=invalidate, pk=pk, **kwargs)
            retval = cached if isinstance(cached, cls) else None

        if plugin:
            found = _get_model_by_plugin_meta(plugin.id)
            retval = found if isinstance(found, cls) else None

        return retval

    @classmethod
    def get_cached_data_by_plugin(cls, plugin: PluginMeta, invalidate: bool = False) -> Union["PluginDataSql", None]:
        """
        Return the PluginDataSql of a plugin, from the cache if it is there.

        :param plugin: The plugin's metadata.
        :param invalidate: Clear the cached copy, and read it again.
        :returns: The PluginDataSql.
        :raises PluginDataSql.DoesNotExist: If the plugin has none.
        """

        # mypy types cls.objects inside a nested function as an unbound Self, so
        # the getter reads through the concrete class, and the caller narrows.
        model: type[PluginDataSql] = cls

        @cache_results()
        def data_by_plugin_id(plugin_id: int) -> Optional["PluginDataSql"]:
            """
            Read the PluginDataSql of a plugin from the database.

            The result is cached, by the plugin's id.

            :param plugin_id: The id of the plugin's PluginMeta.
            :returns: The PluginDataSql, with its plugin.
            :raises DoesNotExist: If the plugin has no PluginDataSql, which isn't cached.
            """
            try:
                retval = model.objects.select_related("plugin").get(plugin_id=plugin_id)
                logger.debug(
                    "fetched and cached PluginDataSql for plugin_id: %s",
                    plugin_id,
                )
                return retval
            except cls.DoesNotExist as e:
                logger.warning(
                    "Data not found for plugin_id: %s",
                    plugin_id,
                )
                raise cls.DoesNotExist(f"No {cls.formatted_class_name} found for plugin_id: {plugin_id}") from e

        if invalidate:
            data_by_plugin_id.invalidate(plugin.id)  # type: ignore[union-attr]

        return data_by_plugin_id(plugin.id)  # type: ignore[return-value]
