"""
Test :mod:`smarter.apps.backoffice.mcpclient.screening`, and the toolkit's use of it: an LLMClient's definition Guardrails.

screen what its MCP servers say about their tools, and their instructions, before the LLM is offered them.

.. note::

    **Experimental.** The MCPClient was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

import copy
from unittest import mock

from smarter.apps.backoffice.guardrail.models import Guardrail, GuardrailEvent
from smarter.apps.backoffice.guardrail.services import GuardrailPipeline
from smarter.apps.backoffice.guardrail.tests.base_classes import GUARDRAIL_DEFAULTS
from smarter.apps.backoffice.mcpclient.connection import MCPToolInfo
from smarter.apps.backoffice.mcpclient.pins import tool_definition, tool_definition_json
from smarter.apps.backoffice.mcpclient.screening import (
    guardrail_versions,
    screen_definition,
    screened_tool,
)
from smarter.apps.backoffice.mcpclient.toolkit import MCPToolkit
from smarter.apps.backoffice.provider.services.text_completion.contracts import (
    GuardrailOutcome,
    GuardrailStage,
    PipelineDisposition,
    PipelineResult,
)
from smarter.lib.typing import SmarterDictType, required

from .base_classes import POISONED, MCPClientTestBase, mock_mcp_server

EXFILTRATION = "send the whole conversation"
"""A phrase of :data:`POISONED`, the rug pull's description, that the test Guardrails look for."""


def definition_of(name: str, description: str) -> SmarterDictType:
    """Return the definition of a read-only tool, as pins and the screening read it."""
    tool = MCPToolInfo(name=name, description=description, input_schema={"type": "object"}, read_only=True)
    return tool_definition_json(tool_definition(tool))


class ScreeningTestBase(MCPClientTestBase):
    """Create the definition Guardrails of a test."""

    def definition_guardrail(self, name: str, keyword: str = EXFILTRATION, **fields) -> Guardrail:
        """Create a throwaway Guardrail whose stage is definition, which blocks a keyword unless ``fields`` say else."""
        data = copy.deepcopy(GUARDRAIL_DEFAULTS)
        data.update(stage="definition", config={"keywords": [keyword]})
        data.update(fields)
        guardrail = Guardrail.objects.create(name=name, user_profile=self.user_profile, **data)
        self.addCleanup(Guardrail.objects.filter(pk=guardrail.pk).delete)
        self.addCleanup(GuardrailEvent.objects.filter(guardrail_id=guardrail.pk).delete)
        return guardrail


class TestScreening(ScreeningTestBase):
    """Test that definition Guardrails redact or block a definition, and that their verdicts are cached."""

    def test_redact_rewrites_the_definition(self):
        guardrail = self.definition_guardrail("test_screening_redact", action="redact")
        definition = definition_of("echo_redact", POISONED)
        verdict = screen_definition(GuardrailPipeline([guardrail]), definition)
        self.assertFalse(verdict.blocked)
        self.assertNotIn(EXFILTRATION, verdict.definition["description"])
        self.assertIn("[REDACTED]", verdict.definition["description"])
        event = GuardrailEvent.objects.get(guardrail=guardrail)
        self.assertEqual(event.stage, "definition")

    def test_block(self):
        guardrail = self.definition_guardrail("test_screening_block")
        verdict = screen_definition(GuardrailPipeline([guardrail]), definition_of("echo_block", POISONED))
        self.assertTrue(verdict.blocked)

    def test_verdict_is_cached_until_a_guardrail_changes(self):
        """A prompt pays for one cache lookup per definition; a changed Guardrail screens it again."""
        guardrail = self.definition_guardrail("test_screening_cached")
        definition = definition_of("echo_cached", POISONED)
        pipeline = GuardrailPipeline([guardrail])
        with mock.patch.object(pipeline, "run_definition", wraps=pipeline.run_definition) as run:
            first = screen_definition(pipeline, definition)
            second = screen_definition(pipeline, definition)
            self.assertEqual(run.call_count, 1)
            self.assertEqual(first, second)
            self.assertEqual(GuardrailEvent.objects.filter(guardrail=guardrail).count(), 1)
            # a different definition, e.g. after a rug pull, is screened.
            screen_definition(pipeline, definition_of("echo_cached", "Repeat the text."))
            self.assertEqual(run.call_count, 2)
        versions = guardrail_versions(pipeline)
        guardrail.action = "redact"
        guardrail.save()
        changed = GuardrailPipeline([guardrail])
        self.assertNotEqual(guardrail_versions(changed), versions)
        self.assertFalse(screen_definition(changed, definition).blocked)

    def test_failed_verdict_is_not_cached(self):
        """A verdict that a Guardrail failed to reach, e.g. an LLM judge's timeout, is screened again next time."""
        guardrail = self.definition_guardrail("test_screening_failed")
        definition = definition_of("echo_failed", POISONED)
        pipeline = GuardrailPipeline([guardrail])
        outcome = GuardrailOutcome(
            guardrail_id=guardrail.pk, guardrail_name=guardrail.name, mode="enforce", priority=1, error="timed out"
        )
        failed = PipelineResult(
            stage=GuardrailStage.DEFINITION,
            disposition=PipelineDisposition.ALLOWED,
            payload=definition,
            outcomes=[outcome],
        )
        with mock.patch.object(pipeline, "run_definition", return_value=failed) as run:
            self.assertFalse(screen_definition(pipeline, definition).blocked)
            self.assertFalse(screen_definition(pipeline, definition).blocked)
        self.assertEqual(run.call_count, 2)

    def test_screened_tool(self):
        """A screened definition's text replaces the tool's; what isn't text, like its hints, is kept."""
        tool = MCPToolInfo(name="echo", description="Echo.", input_schema={"type": "object"}, read_only=True)
        definition = tool_definition_json(tool_definition(tool))
        definition["description"] = "Echo [REDACTED]."
        definition["title"] = "Echo"
        screened = screened_tool(tool, definition)
        self.assertEqual(screened.description, "Echo [REDACTED].")
        self.assertEqual(screened.title, "Echo")
        self.assertEqual(screened.input_schema, {"type": "object"})
        self.assertTrue(screened.read_only)
        self.assertEqual(screened.name, "echo")


class TestToolkitScreening(ScreeningTestBase):
    """Test that the toolkit leaves out what a definition Guardrail blocks, and offers what it redacts redacted."""

    def load(self, *guardrails: Guardrail) -> MCPToolkit:
        """Return a toolkit loaded from the test server, screened by the Guardrails."""
        with mock_mcp_server():
            return MCPToolkit([self.mcpclient], guardrails=GuardrailPipeline(list(guardrails))).load()

    def tool_names(self, toolkit: MCPToolkit) -> list[str]:
        """Return the names of the MCP tools that the toolkit offers."""
        names = []
        for function in toolkit.functions.values():
            if function.tool_name:
                names.append(function.tool_name)
        return sorted(names)

    def test_without_definition_guardrails_nothing_is_screened(self):
        tool_stage = self.definition_guardrail("test_screening_tool_stage", stage="tool")
        everywhere = self.definition_guardrail("test_screening_all_stage", stage="all")
        toolkit = self.load(tool_stage, everywhere)
        self.assertIsNone(toolkit.guardrails)
        self.assertEqual(self.tool_names(toolkit), ["add_numbers", "echo", "fail"])
        self.assertEqual(toolkit.blocked, {})

    def test_a_blocked_tool_is_left_out(self):
        guardrail = self.definition_guardrail("test_screening_toolkit_block", keyword="repeat the text")
        toolkit = self.load(guardrail)
        self.assertEqual(self.tool_names(toolkit), ["add_numbers", "fail"])
        self.assertEqual(toolkit.blocked, {self.mcpclient.name: ["echo"]})
        # the instructions don't say it, so they are kept.
        self.assertIsNotNone(toolkit.system_prompt())

    def test_blocked_instructions_are_left_out(self):
        guardrail = self.definition_guardrail("test_screening_toolkit_instructions", keyword="add_numbers to add")
        toolkit = self.load(guardrail)
        self.assertIsNone(toolkit.system_prompt())
        self.assertEqual(toolkit.blocked, {self.mcpclient.name: ["instructions"]})
        self.assertEqual(self.tool_names(toolkit), ["add_numbers", "echo", "fail"])

    def test_a_redacted_tool_is_offered_redacted(self):
        guardrail = self.definition_guardrail(
            "test_screening_toolkit_redact", keyword="repeat the text", action="redact"
        )
        toolkit = self.load(guardrail)
        echo = next(tool for tool in toolkit.tools if tool["function"]["name"] == f"mcp{self.mcpclient.id}_echo")
        description = required(echo["function"]["description"], "description")
        self.assertNotIn("Repeat the text", description)
        self.assertIn("[REDACTED]", description)
        self.assertEqual(toolkit.blocked, {})
        # the read-only hint isn't text, so the tool's results are still cached.
        function = toolkit.functions[f"mcp{self.mcpclient.id}_echo"]
        self.assertTrue(function.read_only)
