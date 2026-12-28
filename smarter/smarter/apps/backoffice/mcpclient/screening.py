"""
Screen what an MCP server says about its tools, and its instructions, with an LLMClient's definition guardrails.

A tool's description, the descriptions in its input schema, and the server's instructions are text that the server
wrote, and that the LLM reads as soon as it is offered the tool: a poisoned description works without the tool ever
being called. Pinning (:mod:`smarter.apps.backoffice.mcpclient.pins`) withholds a definition that changed until someone approves
it, but it trusts the first catalog, and a person who approves a change may miss an instruction hidden in it. The
Guardrails whose stage is ``definition`` screen every definition that an LLMClient would offer, before it does:

- A Guardrail that blocks a definition withholds that tool, or the instructions, from the LLMClient's prompt, and the
  user is told which. The pin is left alone, so the LLMClients with other Guardrails still offer it.
- A Guardrail that redacts or transforms a definition rewrites the text that the LLM reads.
- ``flag``, and a Guardrail in ``monitor`` mode, only record a GuardrailEvent.

Definitions change rarely, so each verdict is cached for :data:`DEFINITION_VERDICT_TIMEOUT` seconds, keyed by the
LLMClient, the id and last change of each of its definition Guardrails, and the definition's fingerprint
(:func:`~smarter.apps.backoffice.mcpclient.pins.fingerprint`). A prompt then costs one cache lookup per definition, and an LLM
judge is called once per definition, not once per prompt. A verdict that a Guardrail failed to reach is never cached.
"""

import dataclasses
from typing import TYPE_CHECKING

from cache_results import cache_results
from mcp import types as mcp_types
from pydantic import BaseModel, ConfigDict, Field

from smarter.apps.backoffice.provider.services.text_completion.contracts import (
    GuardrailStage,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .connection import MCPToolInfo
from .pins import fingerprint

if TYPE_CHECKING:
    from smarter.apps.backoffice.guardrail.services.pipeline import GuardrailPipeline

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MCPCLIENT_LOGGING])

DEFINITION_VERDICT_TIMEOUT = 60 * 60 * 24
"""How long a definition's verdict is cached, in seconds: a day."""

GuardrailVersions = tuple[tuple[int, str], ...]
"""The id and last change (``updated_at``, ISO 8601) of each definition Guardrail of an LLMClient."""


class ScreenedDefinition(BaseModel):
    """
    What the definition Guardrails made of a definition.

    :ivar blocked: Whether a Guardrail blocked it.
    :ivar definition: The definition as the Guardrails left it, e.g. redacted: an :class:`mcp.types.Tool` as JSON, or
        ``{"instructions": ...}``.
    """

    model_config = ConfigDict(extra="forbid")

    blocked: bool = Field(..., description="Whether a Guardrail blocked the definition.")
    definition: SmarterDictType = Field(..., description="The definition, as the Guardrails left it.")


class _UncachedVerdict(Exception):
    """Raised inside the cached function so that a verdict that a Guardrail failed to reach is not cached."""

    def __init__(self, verdict: ScreenedDefinition):
        """
        Initialize the exception.

        :param verdict: The verdict, which the caller returns without caching it.
        """
        super().__init__("a definition guardrail failed to run")
        self.verdict = verdict


def guardrail_versions(pipeline: "GuardrailPipeline") -> GuardrailVersions:
    """
    Return the id and last change of each of a pipeline's definition Guardrails, for the cache key.

    :param pipeline: The LLMClient's guardrail pipeline.
    :returns: The versions, in the pipeline's order.
    """
    versions = []
    for guardrail in pipeline.guardrails_for(GuardrailStage.DEFINITION):
        changed = guardrail.updated_at.isoformat() if guardrail.updated_at else ""
        versions.append((guardrail.pk, changed))
    return tuple(versions)


def screen_definition(pipeline: "GuardrailPipeline", definition: SmarterDictType) -> ScreenedDefinition:
    """
    Return what a pipeline's definition Guardrails make of a definition, from the cache if possible.

    :param pipeline: The LLMClient's guardrail pipeline.
    :param definition: An :class:`mcp.types.Tool` as JSON, from :func:`~smarter.apps.backoffice.mcpclient.pins.tool_definition_json`,
        or ``{"instructions": ...}``.
    :returns: The verdict.
    """
    llmclient_id = 0
    if pipeline.llmclient is not None:
        llmclient_id = pipeline.llmclient.pk

    # the definition is not an argument: its fingerprint is, and stands for it in the key.
    @cache_results(timeout=DEFINITION_VERDICT_TIMEOUT)
    def cached_verdict(llmclient_id: int, versions: GuardrailVersions, digest: str) -> ScreenedDefinition:
        """
        Run the pipeline's definition Guardrails.

        The verdict is cached.

        :param llmclient_id: The id of the LLMClient.
        :param versions: The version of each Guardrail, so that changing one changes the key.
        :param digest: The hash of the definition.
        :returns: The verdict.
        :raises _UncachedVerdict: If a Guardrail failed to run. It holds the verdict, which isn't cached.
        """
        result = pipeline.run_definition(definition)
        verdict = ScreenedDefinition(blocked=result.blocked, definition=result.definition())
        for outcome in result.outcomes:
            if outcome.error:
                raise _UncachedVerdict(verdict)
        return verdict

    versions = guardrail_versions(pipeline)
    digest = fingerprint(definition)
    try:
        verdict = cached_verdict(llmclient_id, versions, digest)
    except _UncachedVerdict as e:
        logger.warning("a definition guardrail failed to run, so its verdict on %s is not cached.", digest[:12])
        verdict = e.verdict
    return verdict


def screened_tool(tool: MCPToolInfo, definition: SmarterDictType) -> MCPToolInfo:
    """
    Return a tool with the title, description and input schema of its screened definition.

    :param tool: The tool, from the server's catalog.
    :param definition: Its definition, as the Guardrails left it.
    :returns: The tool, with the screened text.
    """
    screened = mcp_types.Tool.model_validate(definition)
    description = screened.description or ""
    input_schema = dict(screened.input_schema)
    retval = dataclasses.replace(tool, title=screened.title, description=description, input_schema=input_schema)
    return retval


__all__ = [
    "DEFINITION_VERDICT_TIMEOUT",
    "ScreenedDefinition",
    "guardrail_versions",
    "screen_definition",
    "screened_tool",
]
