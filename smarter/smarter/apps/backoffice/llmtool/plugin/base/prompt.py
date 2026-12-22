"""A plugin's PluginPrompt: its system role, model and settings."""

from typing import Optional

from smarter.apps.backoffice.llmtool.models import PluginPrompt
from smarter.apps.backoffice.llmtool.plugin.base.common import PLUGIN_KEY, should_log
from smarter.apps.backoffice.llmtool.plugin.base.meta import PluginMetaRecord
from smarter.apps.backoffice.llmtool.serializers import PluginPromptSerializer
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class PluginPromptRecord(PluginMetaRecord):
    """A plugin's ``PluginPrompt`` row and its serializer."""

    @property
    def plugin_prompt(self) -> Optional[PluginPrompt]:
        """
        Return the plugin prompt.

        :return: The plugin prompt.
        :rtype: PluginPrompt

        :raises SmarterPluginError: If the PluginPrompt does not exist.
        """
        if self._plugin_prompt:
            return self._plugin_prompt
        if not self.plugin_meta:
            return None
        try:
            self._plugin_prompt = PluginPrompt.get_cached_prompt_by_plugin(plugin=self.plugin_meta)
        except PluginPrompt.DoesNotExist:
            if self._manifest and self._manifest.spec and self._manifest.spec.prompt:
                self._plugin_prompt = PluginPrompt.objects.create(
                    plugin=self.plugin_meta,
                    system_role=self._manifest.spec.prompt.systemRole,
                    model=self._manifest.spec.prompt.model,
                    temperature=self._manifest.spec.prompt.temperature,
                    max_completion_tokens=self._manifest.spec.prompt.maxTokens,
                )
                logger.warning(
                    "PluginPrompt did not exist for plugin %s %s %s. Created from manifest.",
                    self.plugin_meta.name,
                    self.plugin_meta.kind,
                    self.user_profile,
                )
        return self._plugin_prompt

    @property
    def plugin_prompt_serializer(self) -> Optional[PluginPromptSerializer]:
        """
        Return the plugin prompt serializer.

        :return: The plugin prompt serializer.
        :rtype: Optional[PluginPromptSerializer]
        """
        if not self._plugin_prompt_serializer:

            self._plugin_prompt_serializer = PluginPromptSerializer(self.plugin_prompt)
        return self._plugin_prompt_serializer

    @property
    def plugin_prompt_django_model(self) -> Optional[SmarterDictType]:
        """
        Return the plugin prompt definition as a json object that can be used to load the Django ORM model.

        :return: The plugin prompt definition as a dictionary.
        :rtype: Optional[SmarterDictType]
        """
        if not self._plugin_prompt_django_model:
            if self._manifest:
                self._plugin_prompt_django_model = {
                    PLUGIN_KEY: self.plugin_meta,
                    "system_role": (
                        self.manifest.spec.prompt.systemRole if self.manifest and self.manifest.spec else None
                    ),
                    "model": self.manifest.spec.prompt.model if self.manifest and self.manifest.spec else None,
                    "temperature": (
                        self.manifest.spec.prompt.temperature if self.manifest and self.manifest.spec else None
                    ),
                    "max_completion_tokens": (
                        self.manifest.spec.prompt.maxTokens if self.manifest and self.manifest.spec else None
                    ),
                }
        return self._plugin_prompt_django_model
