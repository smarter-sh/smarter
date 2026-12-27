"""
Test the account app's Celery tasks.

The tests call each task as a function, so it runs in this process and not in a worker.
"""

from decimal import Decimal
from unittest.mock import MagicMock, patch

from smarter.apps.core.account.models import Charge, ChargeTypes
from smarter.apps.core.account.tasks.billing import (
    aggregate_records,
    create_charge,
    evaluate_budget_constraints,
)
from smarter.apps.core.account.tasks.contacts import send_slack_invitation_emails
from smarter.apps.core.journal.context import new_journal_key
from smarter.lib.unittest.base_classes import SmarterTestBase

BILLING = "smarter.apps.core.account.tasks.billing"
CONTACTS = "smarter.apps.core.account.tasks.contacts"


class TestAccountTasks(SmarterTestBase):
    """
    Test the billing tasks: create_charge, aggregate_records and evaluate_budget_constraints.

    A charge without a cost is priced from its tokens. It stores the LLM and the journal key by which the usage reports
    join a request's charges. A failure to create one is logged and not raised. The price, the aggregation and the
    evaluation of budgets are patched, and each test charges a made-up record locator of its own.
    """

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

    def test_create_charge_prices_the_tokens_as_priced_as(self):
        """A charge with priced_as is priced with that provider name's prices, not its own provider's."""
        with patch(f"{BILLING}.LLMPrices.cost_of", return_value=Decimal("0.5")) as cost_of:
            create_charge(
                resource_locator=self.resource_locator,
                charge_type=ChargeTypes.PROMPT_COMPLETION.value,
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                provider="my_anthropic",
                priced_as="anthropic",
                model="claude-haiku-5-5",
            )
        self.assertEqual(cost_of.call_args.kwargs["provider"], "anthropic")

    def test_create_charge_stores_the_model_and_journal_key(self):
        """The charge has the called LLM and the request's journal key, by which the usage reports join charges."""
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
    """
    Test that the task sends the due Slack invitations only if its switch is on and email is configured.

    :meth:`setUp` patches the switch, the infrastructure email service and AccountContact, so that by default the task
    would send; a test then turns one of them off. No email is sent.
    """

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
