"""Offer the LLM a search tool for each of the LLMClient's Vectorsearches."""

from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.receivers import (
    llm_tool_presented,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.const import (
    should_log,
)
from smarter.apps.backoffice.vectorsearch.toolkit import VectorsearchToolkit
from smarter.lib import logging

from .extensions import (
    ExtensionToolsMixin,
)

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


class VectorsearchToolsMixin(ExtensionToolsMixin):
    """Offer the LLM a search tool for each of the LLMClient's Vectorsearches."""

    def handle_vectorsearches(self) -> None:
        """
        Offer the LLM a search tool for each of the LLMClient's Vectorsearches.

        The LLMClient's enabled Vectorsearches, listed in its manifest's ``spec.vectorsearches``, are
        loaded into a :class:`~smarter.apps.backoffice.vectorsearch.toolkit.VectorsearchToolkit`, whose tools,
        one per Vectorsearch, are added to the request. The LLM calls one with a search query, and
        answers from the passages that the search returns.

        :returns: None
        :rtype: None
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.models import LLMClientVectorsearches

        self.vectorsearch_toolkit = None
        llmclient = self.prompt.llmclient if isinstance(self.prompt, Prompt) else None
        if llmclient is None:
            return
        vectorsearches = LLMClientVectorsearches.vectorsearches_for(llmclient)
        if not vectorsearches:
            return
        logger.debug(
            "loading vectorsearches: %s",
            [vectorsearch.name for vectorsearch in vectorsearches],
        )
        self.vectorsearch_toolkit = VectorsearchToolkit(vectorsearches)
        if self.tools is None:
            self.tools = []
        if self.available_functions is None:
            self.available_functions = {}
        for tool in self.vectorsearch_toolkit.tools:
            self.tools.append(tool)
            self.available_functions[tool["function"]["name"]] = self.vectorsearch_toolkit.call
            llm_tool_presented.send(sender=self.handle_vectorsearches, tool=tool, plugin=None)
        names = ", ".join(vectorsearch.name for vectorsearch in vectorsearches)
        self.append_note(
            f"Smarter added a search tool for these vectorsearches: {names}",
        )


__all__ = ["VectorsearchToolsMixin"]
