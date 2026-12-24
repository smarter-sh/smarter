"""
Test :mod:`smarter.apps.backoffice.guardrail.models`.

.. note::

    **Experimental.** The Guardrail was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

from django.db import IntegrityError, transaction

from smarter.apps.backoffice.guardrail.manifest.enum import (
    SAMGuardrailAction,
    SAMGuardrailCategory,
    SAMGuardrailMode,
    SAMGuardrailStage,
    SAMGuardrailStrategy,
)
from smarter.apps.backoffice.guardrail.manifest.models.guardrail.const import (
    DEFAULT_MESSAGE,
    DEFAULT_REPLACEMENT,
)
from smarter.apps.backoffice.guardrail.models import (
    Guardrail,
    GuardrailAction,
    GuardrailCategory,
    GuardrailMode,
    GuardrailStage,
    GuardrailStrategy,
)
from smarter.apps.backoffice.guardrail.serializers import GuardrailSerializer

from .base_classes import GuardrailTestBase


class TestGuardrailModels(GuardrailTestBase):
    """Test the Guardrail model."""

    def test_choices_match_the_manifest(self):
        """Test that the model's choices match the manifest's enums."""
        for choices, enum in (
            (GuardrailStage, SAMGuardrailStage),
            (GuardrailCategory, SAMGuardrailCategory),
            (GuardrailStrategy, SAMGuardrailStrategy),
            (GuardrailAction, SAMGuardrailAction),
            (GuardrailMode, SAMGuardrailMode),
        ):
            self.assertEqual(sorted(choices.values), sorted(enum.all()), choices)

    def test_helpers(self):
        """Test settings, effective_replacement, effective_message and runs_on."""
        g = Guardrail(stage="both", config=None)
        self.assertEqual(g.settings, {})
        self.assertEqual(g.effective_replacement, DEFAULT_REPLACEMENT)
        self.assertEqual(g.effective_message, DEFAULT_MESSAGE)
        self.assertTrue(g.runs_on("input") and g.runs_on("output"))
        g = Guardrail(stage="output", replacement="", message="No.")
        self.assertEqual(g.effective_replacement, "")
        self.assertEqual(g.effective_message, "No.")
        self.assertFalse(g.runs_on("input"))
        self.assertFalse(Guardrail(stage="both").runs_on("tool"))
        self.assertTrue(Guardrail(stage="tool").runs_on("tool"))
        self.assertFalse(Guardrail(stage="tool").runs_on("input"))
        everywhere = Guardrail(stage="all")
        self.assertTrue(everywhere.runs_on("input") and everywhere.runs_on("output") and everywhere.runs_on("tool"))
        # all is what the LLM reads in a conversation, not the definitions of the tools it is offered.
        self.assertFalse(everywhere.runs_on("definition"))
        self.assertFalse(Guardrail(stage="both").runs_on("definition"))
        definitions = Guardrail(stage="definition")
        self.assertTrue(definitions.runs_on("definition"))
        self.assertFalse(definitions.runs_on("input") or definitions.runs_on("output") or definitions.runs_on("tool"))
        # nor the arguments of the tool calls that it makes.
        self.assertFalse(everywhere.runs_on("arguments"))
        self.assertFalse(Guardrail(stage="both").runs_on("arguments"))
        self.assertFalse(definitions.runs_on("arguments"))
        arguments = Guardrail(stage="arguments")
        self.assertTrue(arguments.runs_on("arguments"))
        self.assertFalse(arguments.runs_on("tool") or arguments.runs_on("definition"))

    def test_unique_name_per_user_profile(self):
        """Test that a user may not have two Guardrails with the same name."""
        self.new_guardrail("test_models_unique")
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.create_guardrail("test_models_unique")

    def test_serializer(self):
        """Test the serializer."""
        data = GuardrailSerializer(self.new_guardrail("test_models_serializer")).data
        self.assertEqual(data["name"], "test_models_serializer")
        self.assertEqual(data["strategy"], "keyword")
