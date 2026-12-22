"""A plugin's PluginSelector: when an LLM is offered the plugin."""

from typing import Optional

from django.db.models.query import QuerySet

from smarter.apps.backoffice.llmtool.manifest.enum import (
    SAMPluginCommonSpecSelectorKeyDirectiveValues,
)
from smarter.apps.backoffice.llmtool.models import PluginSelector, PluginSelectorHistory
from smarter.apps.backoffice.llmtool.plugin.base.common import PLUGIN_KEY, should_log
from smarter.apps.backoffice.llmtool.plugin.base.meta import PluginMetaRecord
from smarter.apps.backoffice.llmtool.serializers import PluginSelectorSerializer
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class PluginSelectorRecord(PluginMetaRecord):
    """A plugin's ``PluginSelector`` row, its serializer and its history."""

    @property
    def plugin_selector(self) -> Optional[PluginSelector]:
        """
        Return the plugin selector.

        :return: The plugin selector.
        :rtype: Optional[PluginSelector]
        """
        if self._plugin_selector:
            return self._plugin_selector
        if not self.plugin_meta:
            return None

        try:
            self._plugin_selector = PluginSelector.get_cached_selector_by_plugin(plugin=self.plugin_meta)
        except PluginSelector.DoesNotExist:
            if self._manifest and self._manifest.spec and self._manifest.spec.selector:
                self._plugin_selector = PluginSelector.objects.create(
                    plugin=self.plugin_meta,
                    directive=self._manifest.spec.selector.directive,
                    search_terms=self._manifest.spec.selector.searchTerms,
                )
            logger.warning(
                "PluginSelector did not exist for plugin %s %s %s. Created from manifest.",
                self.plugin_meta.name,
                self.plugin_meta.kind,
                self.user_profile,
            )

        return self._plugin_selector

    @property
    def plugin_selector_serializer(self) -> Optional[PluginSelectorSerializer]:
        """
        Return the plugin selector serializer.

        :return: The plugin selector serializer.
        :rtype: Optional[PluginSelectorSerializer]
        """
        if not self._plugin_selector_serializer:

            self._plugin_selector_serializer = PluginSelectorSerializer(self.plugin_selector)
        return self._plugin_selector_serializer

    @property
    def plugin_selector_django_model(self) -> Optional[SmarterDictType]:
        """
        Return the plugin selector definition as a json object.

        :return: The plugin selector definition as a dictionary.
        :rtype: Optional[SmarterDictType]
        """
        if not self._plugin_selector_django_model:
            if self._manifest:
                self._plugin_selector_django_model = {
                    PLUGIN_KEY: self.plugin_meta,
                    "directive": (
                        self.manifest.spec.selector.directive if self.manifest and self.manifest.spec else None
                    ),
                    SAMPluginCommonSpecSelectorKeyDirectiveValues.SEARCHTERMS.value: (
                        self.manifest.spec.selector.searchTerms if self.manifest and self.manifest.spec else None
                    ),
                }
        return self._plugin_selector_django_model

    @property
    def plugin_selector_history(self) -> Optional[QuerySet]:
        """
        Return the plugin selector history serializer.

        :return: The plugin selector history queryset.
        :rtype: Optional[QuerySet]
        """
        if self._plugin_selector_history:
            return self._plugin_selector_history
        try:
            self._plugin_selector_history = PluginSelectorHistory.objects.filter(plugin_selector=self.plugin_selector)
            return self._plugin_selector_history
        except PluginSelectorHistory.DoesNotExist:
            self._plugin_selector_history = None
        return self._plugin_selector_history
