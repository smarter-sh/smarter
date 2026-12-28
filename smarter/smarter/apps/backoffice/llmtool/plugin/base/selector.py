"""
A plugin's PluginSelector: when its tool is offered to the LLM.

It is ``spec.selector`` of the plugin's manifest.
"""

from typing import Optional

from django.db.models.query import QuerySet

from smarter.apps.backoffice.llmtool.manifest.enum import (
    SAMPluginCommonSpecSelectorKeyDirectiveValues,
)
from smarter.apps.backoffice.llmtool.models import PluginSelector, PluginSelectorHistory
from smarter.apps.backoffice.llmtool.serializers import PluginSelectorSerializer
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

from .common import PLUGIN_KEY, should_log
from .meta import PluginMetaRecord

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class PluginSelectorRecord(PluginMetaRecord):
    """
    The part of a plugin that reads its ``PluginSelector`` row, and the history of its selection.

    The history is one row for each prompt that selected the plugin.
    """

    @property
    def plugin_selector(self) -> Optional[PluginSelector]:
        """
        Return the plugin's PluginSelector.

        It is read from the cache or the database. A missing row is created from the manifest, if the plugin has one.

        :returns: The row, or None if there is neither a row nor a manifest.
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
        Return the serializer of the PluginSelector, created on first use.

        :returns: The serializer, whose ``data`` is the manifest's ``spec.selector``.
        """
        if not self._plugin_selector_serializer:

            self._plugin_selector_serializer = PluginSelectorSerializer(self.plugin_selector)
        return self._plugin_selector_serializer

    @property
    def plugin_selector_django_model(self) -> Optional[SmarterDictType]:
        """
        Return the values of the plugin's PluginSelector row, from its manifest.

        :returns: The values, or None if the plugin has no manifest.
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
        Return the records of the prompts that selected the plugin.

        :returns: The :class:`~smarter.apps.backoffice.llmtool.models.PluginSelectorHistory` rows.
        """
        if self._plugin_selector_history:
            return self._plugin_selector_history
        try:
            self._plugin_selector_history = PluginSelectorHistory.objects.filter(plugin_selector=self.plugin_selector)
            return self._plugin_selector_history
        except PluginSelectorHistory.DoesNotExist:
            self._plugin_selector_history = None
        return self._plugin_selector_history
