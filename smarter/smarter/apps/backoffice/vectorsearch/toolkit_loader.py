"""
Load a search tool for each of an LLMClient's Vectorsearches.

:mod:`smarter.apps.backoffice.llmtool.toolkit_loaders` lists this loader (ADR-050).
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.toolkit import ToolkitHost
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .toolkit import VectorsearchToolkit

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.VECTORSEARCH_LOGGING])


def load_toolkit(host: ToolkitHost) -> Optional[VectorsearchToolkit]:
    """
    Load a search tool for each of the prompt's LLMClient's Vectorsearches.

    The LLMClient's enabled Vectorsearches, listed in its manifest's ``spec.vectorsearches``, are loaded into a
    :class:`~smarter.apps.backoffice.vectorsearch.toolkit.VectorsearchToolkit`, with one tool per Vectorsearch. The LLM
    calls one with a search query, and answers from the passages that the search returns.

    :param host: The prompt's harness.
    :returns: The toolkit, or None for a prompt whose LLMClient has no Vectorsearches.
    """
    # imported here: the LLMClient models import the plugins, which import the harness's packages.
    # pylint: disable=import-outside-toplevel
    from smarter.apps.frontoffice.llmclient.models import LLMClientVectorsearches

    prompt = host.prompt
    if prompt is None or prompt.llmclient is None:
        return None
    vectorsearches = LLMClientVectorsearches.vectorsearches_for(prompt.llmclient)
    if not vectorsearches:
        return None
    logger.debug("loading vectorsearches: %s", [vectorsearch.name for vectorsearch in vectorsearches])
    toolkit = VectorsearchToolkit(vectorsearches)
    names = ", ".join(vectorsearch.name for vectorsearch in vectorsearches)
    host.append_note(f"Smarter added a search tool for these vectorsearches: {names}")
    return toolkit


__all__ = ["load_toolkit"]
