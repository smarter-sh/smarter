"""
A plugin's PluginPrompt: its LLM, its system prompt and its settings.

They are ``spec.prompt`` of the plugin's manifest.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.models import PluginPrompt
from smarter.apps.backoffice.llmtool.serializers import PluginPromptSerializer
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

from .common import PLUGIN_KEY, should_log
from .meta import PluginMetaRecord

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class PluginPromptRecord(PluginMetaRecord):
    """
    The part of a plugin that reads its ``PluginPrompt`` row.

    A plugin that has a manifest, but no such row, creates the row from the manifest.
    """

    @property
    def plugin_prompt(self) -> Optional[PluginPrompt]:
        """
        Return the plugin's PluginPrompt.

        It is read from the cache or the database. A missing row is created from the manifest, if the plugin has one.

        :returns: The row, or None if there is neither a row nor a manifest.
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
        Return the serializer of the PluginPrompt, created on first use.

        :returns: The serializer, whose ``data`` is the manifest's ``spec.prompt``.
        """
        if not self._plugin_prompt_serializer:

            self._plugin_prompt_serializer = PluginPromptSerializer(self.plugin_prompt)
        return self._plugin_prompt_serializer

    @property
    def plugin_prompt_django_model(self) -> Optional[SmarterDictType]:
        """
        Return the values of the plugin's PluginPrompt row, from its manifest.

        :returns: The values, or None if the plugin has no manifest.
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
