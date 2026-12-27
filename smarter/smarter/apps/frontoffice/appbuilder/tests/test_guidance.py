"""Test how App Builder reads the guidance in a project's repository."""

from smarter.apps.frontoffice.appbuilder.assistant.guidance import (
    Guidance,
    front_matter_value,
)
from smarter.apps.frontoffice.appbuilder.const import GUIDANCE_PATH
from smarter.lib.unittest.base_classes import SmarterTestBase

SKILL = "---\nname: clinic-development\ndescription: Any change to Clinic: Front Desk, e.g. a tool.\n---\n\n# Clinic\n"
"""A skill whose description, with the app's name in it, isn't valid YAML."""


class TestGuidance(SmarterTestBase):
    """
    Test that App Builder reads a project's skills whatever the app is called.

    The header of a skill is written like YAML and contains the app's name. A name with a colon, such as ``Clinic: Front
    Desk``, makes the header invalid as YAML, and a strict parser would then stop every prompt of that project. The
    tests pass such a skill as text, and check that its whole description is read and listed in the prompt.
    """

    def test_a_description_that_is_not_yaml(self):
        """A colon in a description is part of it."""
        self.assertEqual(front_matter_value(SKILL, "description"), "Any change to Clinic: Front Desk, e.g. a tool.")
        self.assertEqual(front_matter_value("# X\n", "description"), "")

    def test_the_prompt_lists_the_skill(self):
        """An app's name can't stop its prompts."""
        files = {GUIDANCE_PATH: "# Clinic: Front Desk", "skills/clinic-development/SKILL.md": SKILL}
        guidance = Guidance.from_files(files)
        self.assertEqual(list(guidance.skills), ["clinic-development"])
        self.assertIn("- `clinic-development`: Any change to Clinic: Front Desk, e.g. a tool.", guidance.instructions())
