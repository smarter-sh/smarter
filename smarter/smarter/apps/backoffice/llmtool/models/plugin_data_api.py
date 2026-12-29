"""
Provides :class:`PluginDataApi`, the request that an ApiPlugin sends.

Its manifest's broker writes it, and the plugin's class, in :mod:`smarter.apps.backoffice.llmtool.plugin`, reads it when
the LLM calls the plugin's tool.
"""

import re
from typing import Optional, Self, Union
from urllib.parse import urljoin

from cache_results import cache_results
from django.core.validators import MinValueValidator
from django.db import models
from pydantic import ValidationError

from smarter.apps.backoffice.connection.models import ApiConnection
from smarter.apps.backoffice.llmtool.end_user import USER_ID_PARAMETER
from smarter.apps.backoffice.llmtool.manifest.models.common import (
    RequestHeader,
    TestValue,
    UrlParam,
)
from smarter.common.const import SmarterHttpMethods
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json, logging
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .plugin_data_base import PluginDataBase
from .plugin_meta import PluginMeta

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


class PluginDataApi(PluginDataBase):
    """
    The request that an ApiPlugin's tool sends to a REST api, through an ApiConnection.

    It has the endpoint's path, the HTTP method, the url's parameters, the headers and the body. Each may have
    placeholders, e.g. ``{username}``, for the values of the plugin's ``parameters``, which the LLM gives. A placeholder
    that isn't a parameter is refused when the plugin is saved.

    The model sends no request itself. :class:`~smarter.apps.backoffice.llmtool.plugin.api.ApiPlugin` does, through the
    tool worker (ADR-038).
    """

    # pylint: disable=C0115
    class DataTypes:
        """
        The names of the Python types that a value of an ApiPlugin can have.

        They are how the plugin's manifest and rows name a type, not JSON Schema's names.
        """

        INT = "int"
        """A whole number."""

        FLOAT = "float"
        """A number."""

        STR = "str"
        """Text."""

        BOOL = "bool"
        """True or false."""

        LIST = "list"
        """A list."""

        DICT = "dict"
        """An object."""

        NULL = "null"
        """No value."""

        @classmethod
        def all(cls) -> list:
            """
            Return every type.

            :returns: The names.
            """
            return [cls.INT, cls.FLOAT, cls.STR, cls.BOOL, cls.LIST, cls.DICT, cls.NULL]

    connection = models.ForeignKey(
        ApiConnection,
        on_delete=models.CASCADE,
        related_name="plugin_data_api_connection",
        help_text="The API connection associated with this plugin.",
    )
    method = models.CharField(
        max_length=10,
        choices=[
            (SmarterHttpMethods.GET, SmarterHttpMethods.GET),
            (SmarterHttpMethods.POST, SmarterHttpMethods.POST),
            (SmarterHttpMethods.PUT, SmarterHttpMethods.PUT),
            (SmarterHttpMethods.DELETE, SmarterHttpMethods.DELETE),
        ],
        default=SmarterHttpMethods.GET,
        help_text="The HTTP method to use for the API request. Example: 'GET', 'POST'.",
        blank=True,
        null=True,
    )
    endpoint = models.CharField(
        max_length=255,
        help_text="The endpoint path for the API. Example: '/v1/weather'.",
    )
    url_params = models.JSONField(
        help_text="A JSON dict containing URL parameters. Example: {'city': 'San Francisco', 'state': 'CA'}",
        blank=True,
        null=True,
        encoder=json.SmarterJSONEncoder,
    )
    headers = models.JSONField(
        help_text="A JSON dict containing headers to be sent with the API request. Example: {'Authorization': 'Bearer <token>'}",
        blank=True,
        null=True,
        encoder=json.SmarterJSONEncoder,
    )
    body = models.JSONField(
        help_text="A JSON dict containing the body of the API request, if applicable.",
        blank=True,
        null=True,
        encoder=json.SmarterJSONEncoder,
    )
    limit = models.IntegerField(
        help_text="The maximum number of rows to return from the API response.",
        validators=[MinValueValidator(0)],
        blank=True,
        null=True,
    )

    @property
    def url(self) -> str:
        """Return the full URL for the API endpoint."""
        return urljoin(self.connection.base_url, self.endpoint)

    def data(self, params: Optional[SmarterDictType] = None) -> SmarterDictType:
        """
        Return the api request's parameters, endpoint, headers and body.

        :param params: Unused: the endpoint is returned with its placeholders.
        :returns: The api plugin's data.
        """
        return {
            "parameters": self.parameters,
            "endpoint": self.endpoint,
            "headers": self.headers,
            "body": self.body,
        }

    def sanitized_return_data(self, params: Optional[SmarterDictType] = None) -> Union[SmarterDictType, bool]:
        """
        Raise an error: an ApiPlugin's data is its api's response, which its tool call fetches.

        The call goes through the tool runner (:class:`~smarter.apps.backoffice.llmtool.plugin.api.ApiPlugin`, ADR-038),
        which checks the url and holds no credential of the platform's. This model makes no request of its own: a
        request made here would bypass both.

        :param params: Unused.
        :returns: Never.
        :raises NotImplementedError: Always.
        """
        raise NotImplementedError(
            "An ApiPlugin's data comes from its tool call, through the tool runner: see smarter.apps.backoffice.llmtool.plugin.api."
        )

    def validate_endpoint(self) -> None:
        """Validate the endpoint format."""
        if not SmarterValidator.is_valid_url_endpoint(self.endpoint):
            raise SmarterValueError("Endpoint must be a valid cleanstring.")

    def validate_url_params(self) -> None:
        """Validate the URL parameters format."""
        if self.url_params is None:
            return None
        if not isinstance(self.url_params, list):
            raise SmarterValueError(f"url_params must be a list of dictionaries but got: {type(self.url_params)}")

        for url_param in self.url_params:  # type: ignore  # pylint: disable=not-an-iterable
            try:
                # pylint: disable=E1134
                UrlParam(**url_param)
            except (ValidationError, SmarterValueError) as e:
                raise SmarterValueError(
                    f"Invalid url_param structure. Should match the Pydantic model structure, UrlParam: {e}"
                ) from e

    def validate_headers(self) -> None:
        """Validate the headers format."""
        if self.headers is None:
            return None
        if not isinstance(self.headers, list):
            raise SmarterValueError(f"headers must be a list of dictionaries but got: {type(self.headers)}")

        # pylint: disable=E1133
        for header_dict in self.headers:  # type: ignore  # pylint: disable=not-an-iterable
            try:
                # pylint: disable=E1134
                RequestHeader(**header_dict)
            except (ValidationError, SmarterValueError) as e:
                raise SmarterValueError(
                    f"Invalid header structure. Should match the Pydantic model structure, RequestHeader {e}"
                ) from e

    def validate_body(self) -> None:
        """
        Validate the body format.

        Currently nothing to do here.
        """
        if self.body is None:
            return None
        if not isinstance(self.body, dict) and not isinstance(self.body, list):
            raise SmarterValueError(f"body must be a dict or a list but got: {type(self.body)}")

    def validate_test_values(self) -> None:
        """Validate the test values format."""
        if self.test_values is None:
            return None
        if not isinstance(self.test_values, list):
            raise SmarterValueError(f"test_values must be a list of dictionaries but got: {type(self.test_values)}")

        # pylint: disable=E1133
        for test_value in self.test_values:
            try:
                # pylint: disable=E1134
                TestValue(**test_value)
            except (ValidationError, SmarterValueError) as e:
                raise SmarterValueError(
                    f"Invalid test value structure. Should match the Pydantic model structure, TestValue {e}"
                ) from e

    def validate_all_placeholders_in_parameters(self) -> None:
        """Validate that all placeholders in the endpoint, e.g. ``{city}`` in ``v1/weather/{city}/``, are parameters."""
        placeholders = re.findall(r"{(.*?)}", self.endpoint) or []
        parameters = self.parameters or {}
        properties = parameters.get("properties", {})
        logger.debug(
            "Validating the placeholders of the endpoint: %s\n properties: %s, placeholders: %s",
            self.endpoint,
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
        Validate the request, its parameters and its test values.

        Each parameter needs a test value, and each placeholder of the endpoint must be a parameter.

        :returns: True.
        :raises SmarterValueError: If any of them is not valid.
        """
        super().validate()
        self.validate_test_values()
        self.validate_all_parameters_in_test_values()
        self.validate_all_placeholders_in_parameters()
        self.validate_endpoint()
        self.validate_url_params()
        self.validate_headers()
        self.validate_body()
        return True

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

    @classmethod
    def get_cached_data_by_plugin(cls, plugin: PluginMeta, invalidate: bool = False) -> Union["PluginDataApi", None]:
        """
        Return the PluginDataApi of a plugin, from the cache if it is there.

        :param plugin: The plugin's metadata.
        :param invalidate: Clear the cached copy, and read it again.
        :returns: The PluginDataApi.
        :raises PluginDataApi.DoesNotExist: If the plugin has none.
        """

        # mypy types cls.objects inside a nested function as an unbound Self, so
        # the getter reads through the concrete class, and the caller narrows.
        model: type[PluginDataApi] = cls

        @cache_results()
        def data_by_plugin_id(plugin_id: int) -> Optional["PluginDataApi"]:
            """
            Read the PluginDataApi of a plugin from the database.

            The result is cached, by the plugin's id.

            :param plugin_id: The id of the plugin's PluginMeta.
            :returns: The PluginDataApi, with its plugin.
            :raises DoesNotExist: If the plugin has no PluginDataApi, which isn't cached.
            """
            try:
                retval = model.objects.select_related("plugin").get(plugin_id=plugin_id)
                logger.debug(
                    "fetched and cached PluginDataApi for plugin_id: %s",
                    plugin_id,
                )
                return retval
            except cls.DoesNotExist as e:
                logger.warning(
                    "Data not found for plugin_id: %s",
                    plugin_id,
                )
                raise cls.DoesNotExist(f"PluginDataApi not found for plugin_id: {plugin_id}") from e

        if invalidate:
            data_by_plugin_id.invalidate(plugin.id)  # type: ignore[union-attr]

        return data_by_plugin_id(plugin.id)  # type: ignore[return-value]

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
        Return a ``PluginDataApi``, by its id or its plugin, from the cache if it is there.

        :param args: Passed on to the base class.
        :param invalidate: Clear the cached copy, and read it again.
        :param pk: The row's id.
        :param plugin: The plugin's metadata.
        :param kwargs: Passed on to the base class.
        :returns: The row.
        :raises PluginDataApi.DoesNotExist: If there is no such row.
        """
        # pylint: disable=W0621
        logger.debug(
            "called with pk: %s, plugin: %s",
            pk,
            plugin,
        )

        # mypy types cls.objects inside a nested function as an unbound Self, so
        # the getter reads through the concrete class, and the caller narrows.
        model: type[PluginDataApi] = cls

        @cache_results()
        def _get_model_by_plugin_meta(plugin_id: int) -> Optional["PluginDataApi"]:
            """
            Read the PluginDataApi of a plugin from the database.

            The result is cached, by the plugin's id.

            :param plugin_id: The id of the plugin's PluginMeta.
            :returns: The PluginDataApi, with its plugin.
            :raises DoesNotExist: If the plugin has no PluginDataApi, which isn't cached.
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
                raise cls.DoesNotExist(f"PluginDataApi not found for plugin_id: {plugin_id}") from e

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
