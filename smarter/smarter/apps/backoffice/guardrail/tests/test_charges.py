"""
Test :mod:`smarter.apps.backoffice.guardrail.services.charges`, which journals and charges the guardrails' LLM calls.

The usage is recorded as the scored strategies record it, with
:func:`~smarter.apps.backoffice.guardrail.services.strategies.clients.record_usage` in a
:func:`~smarter.apps.backoffice.guardrail.services.strategies.clients.metering_guardrail` context, and the journal's and the
account's Celery tasks are patched, so that nothing reaches a worker.

.. note::

    **Experimental.** The Guardrail was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

import uuid
from types import SimpleNamespace
from unittest.mock import patch

from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.guardrail.services.charges import (
    charge_guardrail_usage,
    charged_locators,
    journal_guardrail_call,
)
from smarter.apps.backoffice.guardrail.services.strategies.clients import (
    GuardrailUsage,
    metered_usage,
    metering_guardrail,
    record_usage,
)
from smarter.apps.core.account.models import ChargeTypes
from smarter.apps.core.account.tests.base_classes import TestAccountQueuedTasksMixin
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.tests.base_classes import TestJournalQueuedTasksMixin
from smarter.lib.typing import SmarterDictType

from .base_classes import GuardrailTestBase

MODULE = "smarter.apps.core.account.billing.model_calls"
"""The shared module that journals and charges the calls."""
PROVIDER_NAME = "openai"
PROVIDER_LOCATOR = "provider-test-guardrail-charges"
MODEL = "test-judge-model"
SOURCE_LOCATOR = "llmclient-test-guardrail-charges"


class TestGuardrailCharges(GuardrailTestBase, TestAccountQueuedTasksMixin, TestJournalQueuedTasksMixin):
    """Test that each guardrail LLM call is journaled once, and charged to everything it is charged to."""

    guardrail: Guardrail

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.guardrail = cls.create_guardrail(
            "test_charges_judge", strategy="llm_judge", config={"judgePrompt": "Judge {text}"}
        )

    def usage(self) -> GuardrailUsage:
        """The usage of one judge call of the class's guardrail, recorded as the real client records it."""
        sdk_usage = SimpleNamespace(prompt_tokens=40, completion_tokens=6, total_tokens=46)
        with metered_usage() as meter:
            with metering_guardrail(self.guardrail.record_locator):
                record_usage(PROVIDER_NAME, MODEL, sdk_usage, PROVIDER_LOCATOR)
        self.assertEqual(len(meter), 1)
        usage = meter[0]
        return usage

    def api_key(self) -> SmarterAuthToken:
        """An unsaved Smarter API key, whose record locator is derived from its key_id."""
        api_key = SmarterAuthToken(key_id=uuid.uuid4())
        return api_key

    def journal_enabled(self, enabled: bool = True) -> None:
        """Turn the journal on or off for this test."""
        patcher = patch(f"{MODULE}.journal_is_enabled", return_value=enabled)
        patcher.start()
        self.addCleanup(patcher.stop)

    def queued_journal_entries(self) -> list[SmarterDictType]:
        """The payload of each journal entry that was queued."""
        delay = self.journal_tasks["create_journal_entry"].delay
        payloads = []
        for call in delay.call_args_list:
            payloads.append(call.args[0])
        return payloads

    def test_charged_locators(self):
        """A call is charged to its guardrail, its provider, the source, the user and the account."""
        usage = self.usage()
        locators = charged_locators(usage, self.user_profile, SOURCE_LOCATOR)
        expected = [
            self.guardrail.record_locator,
            PROVIDER_LOCATOR,
            SOURCE_LOCATOR,
            self.user_profile.record_locator,
            self.account.record_locator,
        ]
        self.assertEqual(locators, expected)

    def test_charged_locators_with_an_api_key(self):
        """The Smarter API key that sent the request is charged last."""
        usage = self.usage()
        api_key = self.api_key()
        locators = charged_locators(usage, self.user_profile, SOURCE_LOCATOR, api_key)
        self.assertEqual(len(locators), 6)
        self.assertEqual(locators[-1], api_key.record_locator)

    def test_charged_locators_skip_the_empty_ones(self):
        """A call with no guardrail, provider or source locator is charged to the user and the account only."""
        usage = GuardrailUsage(PROVIDER_NAME, MODEL, 1, 1, 2)
        locators = charged_locators(usage, self.user_profile, "")
        self.assertEqual(locators, [self.user_profile.record_locator, self.account.record_locator])

    def test_journal_guardrail_call(self):
        """The call's entry is a Guardrail prompt, of the guardrail, with its usage, and the key that sent it."""
        self.journal_enabled()
        usage = self.usage()
        api_key = self.api_key()
        key = journal_guardrail_call(usage, self.user_profile, SOURCE_LOCATOR, api_key)
        self.assertIsNotNone(key)
        [entry] = self.queued_journal_entries()
        self.assertEqual(entry["key"], key)
        self.assertEqual(entry["thing"], SmarterJournalThings.GUARDRAIL.value)
        self.assertEqual(entry["command"], SmarterJournalCliCommands.PROMPT.value)
        self.assertEqual(entry["resource_locator"], self.guardrail.record_locator)
        self.assertEqual(entry["api_key_locator"], api_key.record_locator)
        self.assertEqual(entry["user_id"], self.admin_user.pk)
        self.assertEqual(entry["request"]["source"], SOURCE_LOCATOR)
        self.assertEqual(entry["request"]["model"], MODEL)
        self.assertEqual(entry["response"]["usage"]["totalTokens"], 46)

    def test_journal_guardrail_call_without_an_api_key(self):
        """A request that no Smarter API key sent has an empty api_key_locator."""
        self.journal_enabled()
        usage = self.usage()
        journal_guardrail_call(usage, self.user_profile, SOURCE_LOCATOR)
        [entry] = self.queued_journal_entries()
        self.assertEqual(entry["api_key_locator"], "")

    def test_journal_guardrail_call_while_the_journal_is_off(self):
        """Nothing is journaled while the ENABLE_JOURNAL switch is off."""
        self.journal_enabled(False)
        usage = self.usage()
        key = journal_guardrail_call(usage, self.user_profile, SOURCE_LOCATOR)
        self.assertIsNone(key)
        self.assertEqual(self.queued_journal_entries(), [])

    def test_journal_guardrail_call_failure(self):
        """A failure to queue the entry sends journal_entry_failed, and is never raised."""
        self.journal_enabled()
        usage = self.usage()
        with (
            patch(f"{MODULE}.queue_journal_entry", side_effect=RuntimeError("no broker")),
            patch(f"{MODULE}.journal_entry_failed.send") as failed,
        ):
            key = journal_guardrail_call(usage, self.user_profile, SOURCE_LOCATOR)
        self.assertIsNone(key)
        failed.assert_called_once()
        self.assertEqual(failed.call_args.kwargs["user"], self.admin_user.pk)
        self.assertEqual(failed.call_args.kwargs["thing"], SmarterJournalThings.GUARDRAIL.value)

    def test_charge_guardrail_usage(self):
        """Each call is charged once per locator, with its entry's key, provider and model."""
        self.journal_enabled()
        usage = self.usage()
        api_key = self.api_key()
        charge_guardrail_usage([usage], self.user_profile, SOURCE_LOCATOR, api_key)
        [entry] = self.queued_journal_entries()
        charges = self.account_calls("create_charge")
        charged = [charge["resource_locator"] for charge in charges]
        self.assertEqual(charged, charged_locators(usage, self.user_profile, SOURCE_LOCATOR, api_key))
        for charge in charges:
            with self.subTest(resource_locator=charge["resource_locator"]):
                self.assertEqual(charge["journal_key"], entry["key"])
                self.assertEqual(charge["provider"], PROVIDER_NAME)
                self.assertEqual(charge["model"], MODEL)
                self.assertEqual(charge["charge_type"], ChargeTypes.PROMPT_COMPLETION.value)
                self.assertEqual(charge["prompt_tokens"], 40)
                self.assertEqual(charge["completion_tokens"], 6)
                self.assertEqual(charge["total_tokens"], 46)

    def test_charge_guardrail_usage_while_the_journal_is_off(self):
        """While the journal is off, the calls are still charged, without a key."""
        self.journal_enabled(False)
        usage = self.usage()
        charge_guardrail_usage([usage], self.user_profile, SOURCE_LOCATOR)
        charges = self.account_calls("create_charge")
        self.assertEqual(len(charges), 5)
        for charge in charges:
            self.assertIsNone(charge["journal_key"])

    def test_charge_guardrail_usage_each_call(self):
        """Each call gets an entry of its own, and its charges carry that entry's key."""
        self.journal_enabled()
        first = self.usage()
        second = self.usage()
        charge_guardrail_usage([first, second], self.user_profile)
        entries = self.queued_journal_entries()
        self.assertEqual(len(entries), 2)
        self.assertNotEqual(entries[0]["key"], entries[1]["key"])
        charges = self.account_calls("create_charge")
        keys = [charge["journal_key"] for charge in charges]
        # guardrail, provider, user and account: no source.
        first_keys = [entries[0]["key"]] * 4
        second_keys = [entries[1]["key"]] * 4
        expected = first_keys + second_keys
        self.assertEqual(keys, expected)

    def test_charge_guardrail_usage_logs_a_failed_charge(self):
        """A charge that can't be queued is logged, and the others are still queued."""
        self.journal_enabled(False)
        usage = self.usage()
        outcomes = [RuntimeError("down"), None, None, None]
        with (
            patch("smarter.apps.core.account.tasks.queue.queue_create_charge", side_effect=outcomes) as queue,
            patch(f"{MODULE}.logger") as logger,
        ):
            charge_guardrail_usage([usage], self.user_profile)
        self.assertEqual(queue.call_count, 4)
        logger.error.assert_called_once()
