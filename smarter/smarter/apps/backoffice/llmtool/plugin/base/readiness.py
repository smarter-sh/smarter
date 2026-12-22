"""Whether a plugin is complete, valid, and ready to use."""

from functools import cached_property

from smarter.apps.backoffice.llmtool.models import (
    PluginMeta,
    PluginPrompt,
    PluginSelector,
)
from smarter.apps.backoffice.llmtool.plugin.base.common import (
    SmarterPluginError,
    should_log,
)
from smarter.apps.backoffice.llmtool.plugin.base.prompt import PluginPromptRecord
from smarter.apps.backoffice.llmtool.plugin.base.selector import PluginSelectorRecord
from smarter.apps.backoffice.llmtool.signals import plugin_ready
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class PluginReadiness(PluginSelectorRecord, PluginPromptRecord):
    """
    Validates a plugin's manifest and rows.

    A plugin's truth value is whether it is ready.
    """

    def __bool__(self) -> bool:
        """
        Returns True if the plugin instance is considered valid.

        :return: True if the plugin instance is valid, False otherwise.
        :rtype: bool
        """
        return self.ready

    @cached_property
    # pylint: disable=too-many-return-statements
    def ready(self) -> bool:
        """
        Return whether the plugin is ready.

        :return: True if the plugin is ready, False otherwise.
        :rtype: bool

        :raises SmarterPluginError: If the UserProfile is not set or if any of the plugin components are not of the expected type.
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
        Refresh the plugin.

        :return: True if the plugin is ready after refresh, False otherwise.
        :rtype: bool
        """
        if self.ready and self.id is not None:
            self.id = self.id
            return self.ready
        return False
