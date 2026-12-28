"""
Whether a plugin is complete, valid, and ready to use.

A plugin that isn't ready, e.g. one whose data is missing, is not offered to the LLM.
"""

from functools import cached_property

from smarter.apps.backoffice.llmtool.models import (
    PluginMeta,
    PluginPrompt,
    PluginSelector,
)
from smarter.apps.backoffice.llmtool.signals import plugin_ready
from smarter.lib import logging

from .common import (
    SmarterPluginError,
    should_log,
)
from .prompt import PluginPromptRecord
from .selector import PluginSelectorRecord

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class PluginReadiness(PluginSelectorRecord, PluginPromptRecord):
    """
    The part of a plugin that validates its manifest and its rows.

    A plugin's truth value is whether it is ready.
    """

    def __bool__(self) -> bool:
        """Return whether the plugin is ready."""
        return self.ready

    @cached_property
    # pylint: disable=too-many-return-statements
    def ready(self) -> bool:
        """
        Return whether the plugin's manifest and rows are complete and valid.

        A plugin that is in the database needs its PluginMeta, selector, prompt settings and data, and sends the signal
        ``plugin_ready`` once they pass. One that isn't there yet needs only a valid manifest. They are checked once for
        each plugin object, which keeps the result.

        :returns: True if the plugin is ready.
        :raises SmarterPluginError: If the plugin has no data.
        :raises SmarterValueError: If a row is not valid.
        """

        if not self.user_profile:
            logger.debug(
                "UserProfile is not set.",
            )
            return False

        # ---------------------------------------------------------------------
        # validate the Pydantic model if it exists. This is only set
        # if we arrived here via the cli.
        # ---------------------------------------------------------------------
        if self._manifest:
            self._manifest.model_validate(self._manifest.model_dump())

        # ---------------------------------------------------------------------
        # validate the Django ORM models
        # ---------------------------------------------------------------------
        if self._plugin_meta and not isinstance(self.plugin_meta, PluginMeta):
            logger.error(
                "PluginMeta is not of type PluginMeta.",
            )
            return False

        plugin_meta = self._plugin_meta
        if plugin_meta is not None:
            plugin_meta.validate()
        else:
            # Plugin doesn't exist in Django ORM, so we're done.
            return True

        if not isinstance(self.plugin_selector, PluginSelector):
            logger.error(
                "PluginSelector is not of type PluginSelector.",
            )
            return False

        self.plugin_selector.validate()

        if not isinstance(self.plugin_prompt, PluginPrompt):
            logger.error(
                "PluginPrompt is not of type PluginPrompt.",
            )
            return False

        self.plugin_prompt.validate()

        if self._plugin_data and not isinstance(self.plugin_data, self.plugin_data_class):
            logger.error(
                "PluginData is not of type %s.",
                self.plugin_data_class,
            )
            return False

        plugin_data = self.plugin_data
        if plugin_data is None:
            raise SmarterPluginError(f"{self.formatted_pluginbase_class_name}.ready() PluginData is not available.")
        plugin_data.validate()

        plugin_ready.send(sender=self.__class__, plugin=self)
        return True

    def refresh(self):
        """
        Drop the rows that the plugin holds, and read its PluginMeta from the database again.

        The rows are not validated again: :attr:`ready` keeps its result.

        :returns: True if the plugin is ready and in the database, or False, and nothing is read.
        """
        if self.ready and self.id is not None:
            self.id = self.id
            return self.ready
        return False
