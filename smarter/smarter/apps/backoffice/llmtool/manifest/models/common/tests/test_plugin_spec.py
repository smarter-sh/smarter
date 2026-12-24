"""Test :mod:`smarter.apps.backoffice.llmtool.manifest.models.common.plugin.spec`: a plugin's system role."""

from unittest.mock import patch

from pydantic import ValidationError

from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.spec import (
    SAMPluginCommonSpecPrompt,
)
from smarter.lib.manifest import system_role
from smarter.lib.unittest.base_classes import SmarterTestBase

LONGEST = "a" * system_role.SMARTER_MAX_SYSTEM_ROLE_LENGTH
TOO_LONG = "a" * (system_role.SMARTER_MAX_SYSTEM_ROLE_LENGTH + 1)
PROMPT = {"provider": "openai", "model": "gpt-6-luna", "temperature": 1.0, "maxTokens": 256}


class TestPluginSpecPromptSystemRole(SmarterTestBase):
    """A plugin's system role may be long, is logged when it is unusually long, and is rejected only when absurdly long."""

    def test_system_role(self):
        with patch.object(system_role, "logger") as logger:
            # a system role with punctuation, and one without, are both checked.
            self.assertEqual(
                SAMPluginCommonSpecPrompt(systemRole="Hello, world!", **PROMPT).systemRole, "Hello, world!"
            )
            self.assertEqual(SAMPluginCommonSpecPrompt(systemRole=LONGEST, **PROMPT).systemRole, LONGEST)
        logger.warning.assert_called_once()
        for value in (TOO_LONG, TOO_LONG[:-1] + "!"):
            with self.subTest(clean=value.isalnum()), self.assertRaises(ValidationError):
                SAMPluginCommonSpecPrompt(systemRole=value, **PROMPT)

    def test_schema_publishes_the_maximum(self):
        schema = SAMPluginCommonSpecPrompt.model_json_schema()["properties"]["systemRole"]
        lengths = [schema.get("maxLength")] + [branch.get("maxLength") for branch in schema.get("anyOf", [])]
        self.assertIn(system_role.SMARTER_MAX_SYSTEM_ROLE_LENGTH, lengths)
