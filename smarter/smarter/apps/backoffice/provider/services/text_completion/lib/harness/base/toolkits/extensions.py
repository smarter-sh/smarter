"""Offer the LLM the tools of the LLMClient's Extensions."""

from smarter.apps.backoffice.llmtool.extension.toolkit import ExtensionToolkit
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.receivers import (
    llm_tool_presented,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.const import (
    should_log,
)
from smarter.apps.core.account.models import (
    UserProfile,
)
from smarter.lib import logging

from .mcp import (
    MCPToolsMixin,
)

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


class ExtensionToolsMixin(MCPToolsMixin):
    """Offer the LLM the tools of the LLMClient's Extensions."""

    def handle_extensions(self) -> None:
        """
        Offer the LLM the tools of the LLMClient's extensions.

        The LLMClient's extensions, listed in its manifest's ``spec.extensions``, are loaded
        into an :class:`~smarter.apps.backoffice.llmtool.extension.toolkit.ExtensionToolkit`, whose
        tools are added to the request. An extension that is disabled, not available to the
        LLMClient's account, or whose code does not load, is skipped, and reported in a
        Smarter message.

        :returns: None
        :rtype: None
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.models import LLMClientExtensions

        self.extension_toolkit = None
        llmclient = self.prompt.llmclient if isinstance(self.prompt, Prompt) else None
        if llmclient is None:
            return
        extensions = LLMClientExtensions.extensions_for(llmclient)
        if not extensions:
            return
        logger.debug(
            "loading extensions: %s",
            [extension.slug for extension in extensions],
        )
        self.extension_toolkit = ExtensionToolkit(
            extensions,
            account=getattr(llmclient.user_profile, "account", None),
            user_profile=self.user_profile if isinstance(self.user_profile, UserProfile) else None,
            llmclient=llmclient,
        ).load()
        if self.tools is None:
            self.tools = []
        if self.available_functions is None:
            self.available_functions = {}
        for tool in self.extension_toolkit.tools:
            self.tools.append(tool)
            self.available_functions[tool["function"]["name"]] = self.extension_toolkit.call
            llm_tool_presented.send(sender=self.handle_extensions, tool=tool, plugin=None)
        if self.extension_toolkit.loaded:
            names = ", ".join(extension.slug for extension in self.extension_toolkit.loaded)
            self.append_note(
                f"Smarter added the tools of these extensions: {names}",
            )
        for slug, error in self.extension_toolkit.errors.items():
            self.append_error(
                f"Smarter could not use the {slug} extension: {error}",
            )


__all__ = ["ExtensionToolsMixin"]
