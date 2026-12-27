"""Test :class:`smarter.apps.core.journal.enum.SmarterJournalCliCommands`, for the 'validate' command."""

from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.lib.unittest.base_classes import SmarterTestBase

from .choices import field_choices


class TestSmarterJournalCliCommandsValidate(SmarterTestBase):
    """
    Test that ``validate`` is a command that the journal can record.

    The command must have a past tense, for the messages of its responses, be recognized in the cli api's url, and be a
    choice of ``SAMJournal.command``, which needs a migration. The enumeration comes from smarter-types.
    """

    def test_value(self):
        self.assertEqual(SmarterJournalCliCommands.VALIDATE.value, "validate")
        self.assertIn("validate", SmarterJournalCliCommands.all())

    def test_choices(self):
        self.assertIn(("validate", "validate"), SmarterJournalCliCommands.choices())

    def test_past_tense(self):
        self.assertEqual(SmarterJournalCliCommands.past_tense()["validate"], "validated")

    def test_every_choice_has_a_past_tense(self):
        past_tense = SmarterJournalCliCommands.past_tense()
        for value, _ in SmarterJournalCliCommands.choices():
            self.assertIn(value, past_tense)

    def test_from_url(self):
        """Test that the cli api's validate url is journaled as the 'validate' command."""
        self.assertEqual(SmarterJournalCliCommands.from_url("http://localhost:9357/api/v1/cli/validate/"), "validate")

    def test_journal_model_choices(self):
        """Test that SAMJournal.command accepts 'validate', i.e. migration 0006 matches the enum."""
        choices = field_choices("command")
        self.assertIn("validate", choices)
