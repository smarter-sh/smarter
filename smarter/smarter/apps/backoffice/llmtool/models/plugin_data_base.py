"""Provides :class:`PluginDataBase`, the base class of the models of each kind of plugin's data."""

from abc import abstractmethod
from typing import Optional, Union

from django.db import models

from smarter.common.exceptions import SmarterValueError
from smarter.lib import json
from smarter.lib.django.models import (
    TimestampedModel,
)
from smarter.lib.typing import SmarterDictType

from .plugin_meta import PluginMeta
from .validators import validate_openai_parameters_dict


class PluginDataBase(TimestampedModel):
    """
    The base class of the models of plugins' data.

    It is a table of its own, with the fields that every kind of plugin has: the plugin's metadata, a ``description`` of
    what the plugin returns, the ``parameters`` that the LLM gives when it calls the tool, as the JSON Schema of
    OpenAI's function calling, and ``test_values`` for them. Each kind of plugin's model adds its own.

    A subclass implements :meth:`sanitized_return_data` and :meth:`data`. Its :meth:`validate` extends the checks made
    here, e.g. that every parameter has a test value.
    """

    def __str__(self) -> str:
        """Return the plugin's owner and name."""
        plugin: PluginMeta = self.plugin
        user_profile = plugin.user_profile if self.plugin else "No User Profile"
        user_profile = str(user_profile)
        name = str(plugin.name) if plugin else "No Plugin Name"
        return str("<" + user_profile + " - " + name + ">")

    plugin = models.OneToOneField(PluginMeta, on_delete=models.CASCADE, related_name="plugin_data_base_plugin")

    description = models.TextField(
        help_text="A brief description of what this plugin returns. Be verbose, but not too verbose.",
    )
    parameters = models.JSONField(
        help_text="A JSON dict containing parameter names and data types. Example: {'required': [], 'properties': {'max_cost': {'type': 'float', 'description': 'the maximum cost that a student is willing to pay for a course.'}, 'description': {'enum': ['AI', 'mobile', 'web', 'database', 'network', 'neural networks'], 'type': 'string', 'description': 'areas of specialization for courses in the catalogue.'}}}",
        default=dict,
        blank=True,
        null=True,
        validators=[validate_openai_parameters_dict],
        encoder=json.SmarterJSONEncoder,
    )
    """
    A JSON dict containing parameter names and data types.

    Example: {'required': [], 'properties': {'max_cost': {'type': 'float', 'description': 'the maximum cost that a student is willing to pay for a course.'}, 'description': {'enum': ['AI', 'mobile', 'web', 'database', 'network', 'neural networks'], 'type': 'string', 'description': 'areas of specialization for courses in the catalogue.'}}}
    """

    test_values = models.JSONField(
        help_text="A JSON dict containing test values for each parameter. Example: {'city': 'San Francisco'}",
        blank=True,
        null=True,
        encoder=json.SmarterJSONEncoder,
    )
    """
    A JSON dict containing test values for each parameter.

    Example: {'city': 'San Francisco'}
    """

    @abstractmethod
    def sanitized_return_data(
        self, params: Optional[SmarterDictType] = None
    ) -> Union[SmarterDictType, list, str, bool, None]:
        """
        Return the plugin's data for the LLM.

        Each plugin type returns its own shape: a dict, a list, a string, ``False`` on failure, or ``None`` if there is
        no data.

        :param params: The values of the parameters, which the LLM gave.
        :returns: The data.
        :raises NotImplementedError: If the subclass doesn't implement it.
        """
        raise NotImplementedError

    @abstractmethod
    def data(self, params: Optional[SmarterDictType] = None) -> Optional[SmarterDictType]:
        """
        Return the plugin's data as a dict, or None if there is none.

        :param params: The values of the parameters, which the LLM gave.
        :returns: The data.
        :raises NotImplementedError: If the subclass doesn't implement it.
        """
        raise NotImplementedError

    def validate_all_parameters_in_test_values(self) -> None:
        """
        Check that each of the ``parameters`` has a test value.

        These test values are complete for the parameters ``description`` and ``max_cost``:

        .. code-block:: python

            [
                {"name": "description", "value": "AI"},
                {"name": "max_cost", "value": "500.0"},
            ]

        Nothing is checked if the plugin has no parameters or no test values.

        :raises SmarterValueError: If a parameter has no test value, or either field is malformed.
        """
        if self.parameters is None or self.test_values is None:
            return None
        parameters = self._parsed_parameters()
        if "properties" not in parameters or not isinstance(parameters["properties"], dict):
            raise SmarterValueError(
                "Parameters must be a dict with a 'properties' key containing parameter definitions."
            )
        test_values = self._parsed_test_values()
        if not isinstance(test_values, list):
            raise SmarterValueError(f"test_values must be a list but got: {type(test_values)}")

        properties = parameters["properties"]

        if isinstance(test_values, list):
            self._check_every_parameter_has_a_test_value(properties, test_values)

    def _parsed_parameters(self) -> SmarterDictType:
        """
        Return the ``parameters`` field as a dict, parsing it if it is JSON text.

        :returns: The parameters.
        :raises SmarterValueError: If the field is text that is not valid JSON.
        """
        parameters: SmarterDictType = {}
        try:
            if not isinstance(self.parameters, dict):
                # an empty field, None, raises TypeError here, which the caller reports.
                parameters = json.loads(self.parameters)  # type: ignore[arg-type]
            else:
                parameters = self.parameters
        except json.JSONDecodeError as e:
            raise SmarterValueError(f"Invalid JSON in parameters. This is a bug: {e}") from e
        return parameters

    def _parsed_test_values(self) -> Union[list, SmarterDictType, str, int, float, bool, None]:
        """
        Return the ``test_values`` field, parsing it if it is JSON text.

        :returns: The test values, which are a list when the field is valid.
        :raises SmarterValueError: If the field is text that is not valid JSON.
        """
        try:
            if not isinstance(self.test_values, list):
                # an empty field, None, raises TypeError here, which the caller reports.
                test_values = json.loads(self.test_values)  # type: ignore[arg-type]
            else:
                test_values = self.test_values
        except json.JSONDecodeError as e:
            raise SmarterValueError(f"Invalid JSON in test_values. This is a bug: {e}") from e
        return test_values

    @staticmethod
    def _check_every_parameter_has_a_test_value(properties: SmarterDictType, test_values: list) -> None:
        """
        Check that every parameter has a test value, whose ``name`` is the parameter's.

        :param properties: The ``properties`` of the ``parameters`` field, by parameter name.
        :param test_values: The test values, each a dict with a ``name`` and a ``value``.
        :returns: None
        :raises SmarterValueError: If a parameter has no test value.
        """
        test_values_names = [tv["name"] for tv in test_values if isinstance(tv, dict) and "name" in tv]
        for param_name in properties:
            if param_name not in test_values_names:
                raise SmarterValueError(
                    f"Parameter '{param_name}' is defined in parameters but not in test_values. "
                    "Ensure all parameters have corresponding test values."
                )
            if not any(tv["name"] == param_name for tv in test_values):
                raise SmarterValueError(
                    f"Test value for parameter '{param_name}' is missing. "
                    "Ensure all parameters have corresponding test values."
                )

    @classmethod
    def get_cached_data_by_plugin(cls, plugin: PluginMeta, invalidate: bool = False) -> Union["PluginDataBase", None]:
        """
        Return a plugin's data, cached.

        Subclasses implement it.

        :param plugin: The plugin.
        :param invalidate: Whether to invalidate the cached data first.
        :returns: The plugin's data, or None.
        :raises NotImplementedError: Always, in this base class.
        """
        raise NotImplementedError("Subclasses must implement get_cached_data_by_plugin method.")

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
        # plugins retrieve their data with get_cached_object(plugin=...), which has
        # its own cache. without this, plugins would be served stale data after an update.
        self.get_cached_object(invalidate=True, plugin=self.plugin)  # type: ignore[call-arg]
