"""
Test the journaling and charging of a resource's own calls to an LLM provider.

The functions are in :mod:`smarter.apps.core.account.billing.model_calls`.
"""

from typing import Optional
from unittest.mock import patch

from smarter.apps.core.account.billing import model_calls
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

LOCATOR = "guardrail-test-model-calls"
QUEUE_CREATE_CHARGE = "smarter.apps.core.account.tasks.queue.queue_create_charge"


class TestModelCalls(SmarterTestBase):
    """
    Test the journal entry and the charges of one call to an LLM provider.

    Each payer is charged with the key of the call's journal entry, by which the reports connect the two. While the
    journal is off, no entry is queued, and a failure to queue one never fails the call. The functions that queue the
    entry and the charges are patched, and :meth:`journal` journals one example call.
    """

    def journal(self) -> Optional[str]:
        """Journal one example call, and return the entry's key."""
        usage = model_calls.token_usage_document(40, 6, 46)
        return model_calls.journal_model_call(
            sender=self.journal,
            thing=SmarterJournalThings.GUARDRAIL,
            resource_locator=LOCATOR,
            user_id=None,
            request={"provider": "openai"},
            response={"usage": usage},
        )

    def test_token_usage_document(self):
        """The counts have the journal's camelCase keys."""
        expected = {"promptTokens": 40, "completionTokens": 6, "totalTokens": 46}
        self.assertEqual(model_calls.token_usage_document(40, 6, 46), expected)

    def test_journal_is_off(self):
        """Nothing is queued while the journal is off."""
        with (
            patch.object(model_calls, "journal_is_enabled", return_value=False),
            patch.object(model_calls, "queue_journal_entry") as queue,
        ):
            self.assertIsNone(self.journal())
        queue.assert_not_called()

    def test_journal(self):
        """The entry is a prompt of the resource, and its key is returned for the charges."""
        with (
            patch.object(model_calls, "journal_is_enabled", return_value=True),
            patch.object(model_calls, "queue_journal_entry") as queue,
        ):
            key = self.journal()
        record = queue.call_args.args[0]
        self.assertEqual(record.key, key)
        self.assertEqual(record.resource_locator, LOCATOR)
        self.assertEqual(record.command, SmarterJournalCliCommands.PROMPT.value)

    def test_journal_failure(self):
        """A failure to queue the entry is reported with a signal, and never raised."""
        with (
            patch.object(model_calls, "journal_is_enabled", return_value=True),
            patch.object(model_calls, "queue_journal_entry", side_effect=RuntimeError("no broker")),
            patch.object(model_calls, "journal_entry_failed") as failed,
        ):
            self.assertIsNone(self.journal())
        failed.send.assert_called_once()

    def test_charge(self):
        """Each payer is charged with the journal entry's key, even if charging the first one fails."""
        with (
            patch(QUEUE_CREATE_CHARGE, side_effect=[RuntimeError("no broker"), None]) as queue,
            patch.object(model_calls, "logger") as logger,
        ):
            model_calls.charge_model_call(
                ["first", "second"], 40, 6, 46, provider="openai", model="a-model", journal_key="a-key"
            )
        charged = [call.args[0] for call in queue.call_args_list]
        self.assertEqual(charged, ["first", "second"])
        self.assertEqual(queue.call_args.kwargs["journal_key"], "a-key")
        logger.error.assert_called_once()

    def test_charge_a_media_call(self):
        """A media call is charged as media, not as a completion."""
        with patch(QUEUE_CREATE_CHARGE) as queue:
            model_calls.charge_model_call(["llmclient"], 20, 270, 290, charge_type=model_calls.ChargeTypes.MEDIA)
        self.assertEqual(queue.call_args.args[1], "media")
