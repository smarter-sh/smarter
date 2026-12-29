"""
Provides :class:`PluginDataStatic`, the fixed data of a StaticPlugin.

Its manifest's broker writes it, and the plugin's class, in :mod:`smarter.apps.backoffice.llmtool.plugin`, reads it when
the LLM calls the plugin's tool.
"""

from typing import Any, Optional, Self, Union

from cache_results import cache_results
from django.db import models

from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json, logging
from smarter.lib.django.models import (
    dict_keys_to_list,
    list_of_dicts_to_dict,
    list_of_dicts_to_list,
)
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .plugin_data_base import PluginDataBase
from .plugin_meta import PluginMeta

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PLUGIN_LOGGING])


class PluginDataStatic(PluginDataBase):
    """
    The data that a StaticPlugin's tool returns to the LLM.

    ``static_data`` is JSON: an object, or a list of objects. The LLM asks for one of its keys,
    :attr:`return_data_keys`, and gets that part of it. A list is cut to
    ``smarter_settings.app_llmtool_plugin_max_data_results`` items.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name = "Plugin Static Data"
        verbose_name_plural = "Plugin Static Data"

    static_data = models.JSONField(
        help_text="The JSON data that this plugin returns to OpenAI API when invoked by the user prompt.",
        default=dict,
        encoder=json.SmarterJSONEncoder,
    )
    """The JSON data that this plugin returns to OpenAI API when invoked by the user prompt."""

    def sanitized_return_data(self, params: Optional[SmarterDictType] = None) -> Optional[Union[SmarterDictType, list]]:
        """
        Return the plugin's data for the LLM, as a dict.

        A list of objects is cut to ``smarter_settings.app_llmtool_plugin_max_data_results`` items, and converted with
        :func:`~smarter.common.utils.list_of_dicts_to_dict`.

        :param params: Unused.
        :returns: The data.
        :raises SmarterValueError: If ``static_data`` is neither a dict nor a list.
        """
        retval: Union[SmarterDictType, list, None] = None
        if isinstance(self.static_data, dict):
            return self.static_data
        if isinstance(self.static_data, list):
            retval = self.static_data
            if isinstance(retval, list) and len(retval) > 0:
                if len(retval) > smarter_settings.app_llmtool_plugin_max_data_results:
                    logger.warning(
                        "Truncating static_data to %s items.",
                        {smarter_settings.app_llmtool_plugin_max_data_results},
                    )
                retval = retval[: smarter_settings.app_llmtool_plugin_max_data_results]  # pylint: disable=E1136
                retval = list_of_dicts_to_dict(data=retval)
        else:
            raise SmarterValueError("static_data must be a dict or a list or None")

        return retval

    @property
    def return_data_keys(self) -> Optional[list[str]]:
        """
        Return the keys of the data, nested ones included.

        A list of objects gives one name for each object. At most
        ``smarter_settings.app_llmtool_plugin_max_data_results`` are returned.

        .. code-block:: python

            # static_data = {"a": 1, "b": {"c": 2}}
            plugin_data.return_data_keys
            # ['a', 'b', 'c']

        :returns: The keys, or None if there are none.
        :raises SmarterValueError: If ``static_data`` is neither a dict nor a list.
        """

        retval: Optional[list[Any]] = []
        if isinstance(self.static_data, dict):
            retval = dict_keys_to_list(data=self.static_data)
            retval = list(retval) if retval else None
        elif isinstance(self.static_data, list):
            retval = self.static_data
            if isinstance(retval, list) and len(retval) > 0:
                if len(retval) > smarter_settings.app_llmtool_plugin_max_data_results:
                    logger.warning(
                        "Truncating static_data to %s items.",
                        {smarter_settings.app_llmtool_plugin_max_data_results},
                    )
                retval = retval[: smarter_settings.app_llmtool_plugin_max_data_results]  # pylint: disable=E1136
                retval = list_of_dicts_to_list(data=retval)
        else:
            raise SmarterValueError("static_data must be a dict or a list or None")

        return retval[: smarter_settings.app_llmtool_plugin_max_data_results] if isinstance(retval, list) else retval

    def data(self, params: Optional[SmarterDictType] = None) -> Optional[SmarterDictType]:
        """
        Return the data that is stored as JSON text, as a dict.

        ``static_data`` that is already a dict is not text, so None is returned, and an error is logged.

        :param params: Unused.
        :returns: The data, or None if it is not the JSON text of an object.
        """
        try:
            data = json.loads(self.static_data)
            if not isinstance(data, dict):
                logger.warning("static_data is not a dict, returning None.")
                return None
            return data
        except (json.JSONDecodeError, TypeError) as e:
            logger.error("Failed to decode static_data JSON: %s", e)
            return None

    @classmethod
    def get_cached_data_by_plugin(cls, plugin: PluginMeta, invalidate: bool = False) -> Union["PluginDataStatic", None]:
        """
        Return the PluginDataStatic of a plugin, from the cache if it is there.

        :param plugin: The plugin's metadata.
        :param invalidate: Clear the cached copy, and read it again.
        :returns: The PluginDataStatic.
        :raises PluginDataStatic.DoesNotExist: If the plugin has none.
        """

        # mypy types cls.objects inside a nested function as an unbound Self, so
        # the getter reads through the concrete class, and the caller narrows.
        model: type[PluginDataStatic] = cls

        @cache_results()
        def data_by_plugin_id(plugin_id: int) -> Optional["PluginDataStatic"]:
            """
            Read the PluginDataStatic of a plugin from the database.

            The result is cached, by the plugin's id.

            :param plugin_id: The id of the plugin's PluginMeta.
            :returns: The PluginDataStatic, with its plugin.
            :raises DoesNotExist: If the plugin has no PluginDataStatic, which isn't cached.
            """
            try:
                retval = model.objects.prefetch_related("plugin").get(plugin_id=plugin_id)
                logger.debug(
                    "fetched and cached PluginDataStatic for plugin_id: %s",
                    plugin_id,
                )
                return retval
            except cls.DoesNotExist as e:
                logger.warning(
                    "Data not found for plugin_id: %s",
                    plugin_id,
                )
                raise cls.DoesNotExist(f"PluginDataStatic with plugin_id {plugin_id} does not exist.") from e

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
        Return a ``PluginDataStatic``, by its id or its plugin, from the cache if it is there.

        :param args: Passed on to the base class.
        :param invalidate: Clear the cached copy, and read it again.
        :param pk: The row's id.
        :param plugin: The plugin's metadata.
        :param kwargs: Passed on to the base class.
        :returns: The row.
        :raises PluginDataStatic.DoesNotExist: If there is no such row.
        """
        # pylint: disable=W0621
        logger.debug(
            "called with pk: %s, plugin: %s",
            pk,
            plugin,
        )

        # mypy types cls.objects inside a nested function as an unbound Self, so
        # the getter reads through the concrete class, and the caller narrows.
        model: type[PluginDataStatic] = cls

        @cache_results()
        def _get_model_by_plugin_meta(plugin_id: int) -> Optional["PluginDataStatic"]:
            """
            Read the PluginDataStatic of a plugin from the database.

            The result is cached, by the plugin's id.

            :param plugin_id: The id of the plugin's PluginMeta.
            :returns: The PluginDataStatic, with its plugin.
            :raises DoesNotExist: If the plugin has no PluginDataStatic, which isn't cached.
            """
            try:
                logger.debug(
                    "cache miss for plugin_id: %s",
                    plugin_id,
                )
                retval = model.objects.prefetch_related("plugin").get(plugin_id=plugin_id)
                logger.debug(
                    "fetched and cached PluginDataStatic for plugin_id: %s",
                    plugin_id,
                )
                return retval
            except cls.DoesNotExist as e:
                logger.warning(
                    "Data not found for plugin_id: %s",
                    plugin_id,
                )
                raise cls.DoesNotExist(f"PluginDataStatic with plugin_id {plugin_id} does not exist.") from e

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
