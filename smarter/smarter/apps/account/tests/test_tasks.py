"""
Test the account app's Celery tasks.

The tasks are called directly, which runs
them synchronously, in this process.
"""

from decimal import Decimal
from unittest.mock import MagicMock, patch

from smarter.apps.account.models import Charge, ChargeTypes
from smarter.apps.account.pricing.checker import LLMPriceCheckerResult
from smarter.apps.account.tasks.billing import (
    aggregate_records,
    create_charge,
    evaluate_budget_constraints,
)
from smarter.apps.account.tasks.contacts import send_slack_invitation_emails
from smarter.apps.account.tasks.llm_prices import check_llm_prices
from smarter.lib.journal.context import new_journal_key
from smarter.lib.unittest.base_classes import SmarterTestBase

BILLING = "smarter.apps.account.tasks.billing"
CONTACTS = "smarter.apps.account.tasks.contacts"


class TestAccountTasks(SmarterTestBase):
    """Test create_charge, aggregate_records and evaluate_budget_constraints."""

    def setUp(self):
        super().setUp()
        self.resource_locator = f"test://account_tasks/{self.hash_suffix}"
        self.addCleanup(Charge.objects.filter(resource_locator=self.resource_locator).delete)

    def test_create_charge_with_a_known_cost(self):
        create_charge(
            resource_locator=self.resource_locator,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            prompt_tokens=10,
            completion_tokens=5,
            total_tokens=15,
            total_cost="0.25",
        )
        charge = Charge.objects.get(resource_locator=self.resource_locator)
        self.assertEqual(charge.total_tokens, 15)
        self.assertEqual(charge.total_cost, Decimal("0.25"))

    def test_create_charge_prices_the_tokens(self):
        with patch(f"{BILLING}.LLMPrices.cost_of", return_value=Decimal("0.5")) as cost_of:
            create_charge(
                resource_locator=self.resource_locator,
                charge_type=ChargeTypes.PROMPT_COMPLETION.value,
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                provider="openai",
                model="gpt-4o",
            )
        cost_of.assert_called_once_with(
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            provider="openai",
            model="gpt-4o",
            total_tokens=0,
            prompt_tokens=0,
            completion_tokens=0,
        )
        self.assertEqual(Charge.objects.get(resource_locator=self.resource_locator).total_cost, Decimal("0.5"))

    def test_create_charge_stores_the_model_and_journal_key(self):
        """The charge keeps the LLM it called and its request's journal key, which the usage reports join by."""
        journal_key = new_journal_key()
        create_charge(
            resource_locator=self.resource_locator,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            prompt_tokens=10,
            completion_tokens=5,
            total_tokens=15,
            total_cost="0.25",
            model="gpt-4o",
            journal_key=journal_key,
        )
        charge = Charge.objects.get(resource_locator=self.resource_locator)
        self.assertEqual(charge.model, "gpt-4o")
        self.assertEqual(charge.journal_key, journal_key)
        self.assertIsNone(charge.aggregated_at)

    def test_create_charge_without_a_model_or_journal_key(self):
        """A charge of compute has no model, and one made while the journal is off has no key."""
        create_charge(
            resource_locator=self.resource_locator,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            prompt_tokens=0,
            completion_tokens=0,
            total_tokens=0,
            total_cost="0.01",
        )
        charge = Charge.objects.get(resource_locator=self.resource_locator)
        self.assertEqual(charge.model, "")
        self.assertIsNone(charge.journal_key)

    def test_create_charge_logs_errors(self):
        with patch.object(Charge.objects, "create", side_effect=RuntimeError("db down")):
            with self.assertLogs(BILLING, level="ERROR"):
                create_charge(resource_locator=self.resource_locator, total_cost=0)
        self.assertFalse(Charge.objects.filter(resource_locator=self.resource_locator).exists())

    def test_aggregate_records(self):
        with patch(f"{BILLING}.aggregate_charges") as aggregate_charges:
            aggregate_records()
        aggregate_charges.assert_called_once_with()

    def test_evaluate_budget_constraints(self):
        with patch(f"{BILLING}.evaluate_budgets", return_value=3) as evaluate_budgets:
            self.assertEqual(evaluate_budget_constraints(), 3)
        evaluate_budgets.assert_called_once_with()


class TestSendSlackInvitationEmailsTask(SmarterTestBase):
    """Test that send_slack_invitation_emails sends only with its switch on and email configured."""

    waffle: MagicMock
    infrastructure: MagicMock
    AccountContact: MagicMock

    def setUp(self):
        super().setUp()
        for name in ("waffle", "infrastructure", "AccountContact"):
            patcher = patch(f"{CONTACTS}.{name}")
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        self.waffle.switch_is_active.return_value = True
        self.infrastructure.email.ready = True
        self.AccountContact.send_slack_invitation_emails.return_value = 2

    def test_sends(self):
        self.assertEqual(send_slack_invitation_emails(), 2)
        self.AccountContact.send_slack_invitation_emails.assert_called_once_with()

    def test_switch_off(self):
        self.waffle.switch_is_active.return_value = False
        self.assertEqual(send_slack_invitation_emails(), 0)
        self.AccountContact.send_slack_invitation_emails.assert_not_called()

    def test_email_not_configured(self):
        self.infrastructure.email.ready = False
        self.assertEqual(send_slack_invitation_emails(), 0)
        self.AccountContact.send_slack_invitation_emails.assert_not_called()


class TestCheckLLMPricesTask(SmarterTestBase):
    """Test that check_llm_prices returns how many models' prices the Smarter LLM Price Checker changed."""

    def test_counts_the_changed_prices(self):
        results = [
            LLMPriceCheckerResult(url="https://example.com/a", checked=2, changed=1),
            LLMPriceCheckerResult(url="https://example.com/b", checked=1, changed=1, refused=["x: y"]),
            LLMPriceCheckerResult(url="https://example.com/c", error="HTTP 503"),
        ]
        with patch("smarter.apps.account.pricing.checker.check_llm_prices", return_value=results) as check:
            self.assertEqual(check_llm_prices(), 2)
        check.assert_called_once_with()

    def test_nothing_to_check(self):
        with patch("smarter.apps.account.pricing.checker.check_llm_prices", return_value=[]):
            self.assertEqual(check_llm_prices(), 0)
