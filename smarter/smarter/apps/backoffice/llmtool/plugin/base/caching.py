"""Keeps a plugin's cached rows equal to the database's."""

from collections.abc import Generator
from contextlib import contextmanager
from typing import Type

from smarter.apps.backoffice.llmtool.models import (
    PluginMeta,
    PluginPrompt,
    PluginSelector,
)
from smarter.apps.backoffice.llmtool.plugin.base.common import PluginRowType, should_log
from smarter.apps.backoffice.llmtool.plugin.base.prompt import PluginPromptRecord
from smarter.apps.backoffice.llmtool.plugin.base.selector import PluginSelectorRecord
from smarter.apps.core.account.models import UserProfile
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class PluginCaching(PluginSelectorRecord, PluginPromptRecord):
    """Invalidates a plugin's cached rows, and reads them again from the database when a change rolls back."""

    def cache_invalidations(self) -> None:
        """
        Invalidate cached properties related to the plugin.

         This method is used to clear any cached data associated with the plugin instance, such as
         cached Django ORM model instances or serializers. It ensures that subsequent accesses to these
         properties will fetch fresh data from the database or re-instantiate serializers as needed.

         The following properties are invalidated:

             - ``user_profile``
             - ``plugin_meta``
             - ``plugin_selector``
             - ``plugin_prompt``
             - ``plugin_data``
        """

        if self.user_profile:
            UserProfile.get_cached_object(invalidate=True, pk=self.user_profile.id)  # type: ignore
        if self.plugin_meta:
            PluginMeta.get_cached_object(invalidate=True, pk=self.plugin_meta.id)  # type: ignore
        if self.plugin_selector:
            PluginSelector.get_cached_object(invalidate=True, pk=self.plugin_selector.id)  # type: ignore
        if self.plugin_prompt:
            PluginPrompt.get_cached_object(invalidate=True, pk=self.plugin_prompt.id)  # type: ignore
        if self.plugin_data:
            PluginDataClass = self.plugin_data_class
            PluginDataClass.get_cached_object(invalidate=True, pk=self.plugin_data.id)  # type: ignore

    def stored_or_new_row(self, model_class: Type[PluginRowType]) -> PluginRowType:
        """
        Return this plugin's row of ``model_class``, read from the database, or a new, unsaved one.

        The row is read from the database rather than the cache, because a cached row can be one
        that a failed apply wrote and then rolled back. A plugin that has no row of its own, e.g. one
        that such an apply left behind, gets a new one, which applying its manifest saves.

        :param model_class: ``PluginSelector`` or ``PluginPrompt``.
        :returns: The stored row, or a new one for this plugin's ``PluginMeta``.
        """
        row = model_class.objects.filter(plugin=self.plugin_meta).first()
        if row is not None:
            return row
        logger.warning(
            "plugin %s has no %s. Applying its manifest creates one.",
            self.name,
            model_class.__name__,
        )
        new_row = model_class(plugin=self.plugin_meta)
        return new_row

    def refresh_cached_rows(self) -> None:
        """
        Replace the cached selector and prompt of this plugin with what the database holds.

        ``PluginSelector.save()`` and ``PluginPrompt.save()`` cache the row that they save. When the
        transaction that saved it rolls back, the cache would otherwise keep a row that the database
        doesn't have, and the plugin would read it back as its own.
        """
        plugin_meta = self._plugin_meta
        if not isinstance(plugin_meta, PluginMeta):
            return
        try:
            PluginSelector.get_cached_selector_by_plugin(plugin_meta, invalidate=True)
        except PluginSelector.DoesNotExist:
            logger.debug("plugin %s has no stored PluginSelector to cache.", self.name)
        try:
            PluginPrompt.get_cached_prompt_by_plugin(plugin_meta, invalidate=True)
        except PluginPrompt.DoesNotExist:
            logger.debug("plugin %s has no stored PluginPrompt to cache.", self.name)
        self._plugin_selector = None
        self._plugin_prompt = None

    @contextmanager
    def cached_rows_refreshed_on_failure(self) -> Generator[None]:
        """
        Refresh this plugin's cached rows if the block raises, then raise again.

        Put it outside the block's ``transaction.atomic()``, so that it runs after the rollback, and
        caches what the database holds afterwards. See :meth:`refresh_cached_rows`.
        """
        try:
            yield
        except Exception:
            self.refresh_cached_rows()
            raise
