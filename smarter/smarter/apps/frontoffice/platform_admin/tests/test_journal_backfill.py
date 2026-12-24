"""Test :mod:`smarter.apps.frontoffice.platform_admin.journal_backfill`, which charges the journaled prompts that no report can attribute."""

from datetime import datetime
from datetime import timezone as dt_timezone
from http import HTTPStatus
from typing import Optional

from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.tests.base_classes import (
    TestProviderQueuedTasksMixin,
)
from smarter.apps.core.account.models import Charge, ChargeTypes, LLMPrices
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.context import new_journal_key
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.core.secret.models import Secret
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)
from smarter.apps.frontoffice.platform_admin.journal_backfill import (
    BackfillResult,
    apply_backfill,
    is_workbench_entry,
    plan_backfill,
    usage_of,
)
from smarter.common.conf import smarter_settings
from smarter.lib.typing import SmarterDictType

MODEL = "gpt-6-luna"
SINCE = datetime(2031, 1, 1, tzinfo=dt_timezone.utc)
"""The test entries are in 2031, so that a plan from this day on reads only them."""


def completion(prompt_tokens: int, completion_tokens: int) -> SmarterDictType:
    """A provider's chat completion, as the journal keeps it."""
    usage = {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
    }
    return {"id": "chatcmpl-test", "model": MODEL, "usage": usage}


def llmclient_response(prompt_tokens: int, completion_tokens: int) -> SmarterDictType:
    """An LLMClient prompt's response, whose completion is in ``data``."""
    return {"data": {"contract": 2, "status": 200, "completion": completion(prompt_tokens, completion_tokens)}}


def serialized_request(path: str, host: str) -> SmarterDictType:
    """A serialized request, as the journal keeps it."""
    return {"path": path, "method": "POST", "META": {"HTTP_HOST": host}}


class TestJournalBackfill(TestAccountMixin, TestLLMClientQueuedTasksMixin, TestProviderQueuedTasksMixin):
    """Plan and create the charges of an LLMClient's prompts and the retired passthrough's, from their entries."""

    provider_secret: Secret
    provider: Provider
    llmclient: LLMClient
    api_key: SmarterAuthToken

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.provider_secret = Secret.objects.create(
            user_profile=cls.user_profile,
            name=f"test_journal_backfill_{cls.hash_suffix}",
            description="A fake provider's API key, for unit testing.",
            encrypted_value=Secret.encrypt("sk-test-journal-backfill-not-a-real-key"),
        )
        cls.provider = Provider.objects.create(
            name=f"test_journal_backfill_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            description="A fake OpenAI-compatible provider, for unit testing.",
            base_url="https://api.example-llm.com/v1/",
            api_key=cls.provider_secret,
            is_active=True,
        )
        cls.llmclient = LLMClient.objects.create(
            name=f"test_journal_backfill_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            provider=cls.provider.name,
            deployed=True,
        )
        cls.api_key, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user=cls.admin_user,
            user_profile=cls.user_profile,
            name=f"test_journal_backfill_{cls.hash_suffix}"[:50],
            description="A Smarter API key, for unit testing.",
            is_active=True,
        )

    @classmethod
    def tearDownClass(cls):
        try:
            SmarterAuthToken.objects.filter(pk=cls.api_key.pk).delete()
            LLMClient.objects.filter(pk=cls.llmclient.pk).delete()
            Provider.objects.filter(pk=cls.provider.pk).delete()
            Secret.objects.filter(pk=cls.provider_secret.pk).delete()
        finally:
            super().tearDownClass()

    def entry(
        self,
        thing: str,
        request: SmarterDictType,
        response: SmarterDictType,
        when: datetime,
        user_id: Optional[int] = None,
        resource_locator: str = "",
        api_key_locator: str = "",
        status_code: int = HTTPStatus.OK,
    ) -> SAMJournal:
        """A prompt's journal entry, deleted with its charges after the test."""
        entry = SAMJournal.objects.create_entry(
            key=new_journal_key(),
            created_at=when,
            user_id=user_id,
            thing=thing,
            command="prompt",
            status_code=status_code,
            resource_locator=resource_locator,
            api_key_locator=api_key_locator,
            request=request,
            response=response,
        )
        self.addCleanup(SAMJournal.objects.filter(key=entry.key).delete)
        self.addCleanup(Charge.objects.filter(journal_key=entry.key).delete)
        return entry

    def workbench_prompt(self, when: datetime) -> SAMJournal:
        """The non-admin's prompt of the LLMClient in the web console's workbench, who pays for it."""
        request = serialized_request("/api/v1/workbench/1/prompt/", smarter_settings.environment_platform_domain)
        retval = self.entry(
            "LLMClient",
            request,
            llmclient_response(100, 20),
            when,
            user_id=self.non_admin_user.pk,
            resource_locator=self.llmclient.record_locator,
        )
        return retval

    def deployed_prompt(self, when: datetime) -> SAMJournal:
        """An anonymous prompt of the deployed LLMClient, on its own host, which its owner pays for."""
        retval = self.entry(
            "LLMClient",
            serialized_request("/api/v1/prompt/", "my-llmclient.example.com"),
            llmclient_response(50, 10),
            when,
            resource_locator=self.llmclient.record_locator,
        )
        return retval

    def passthrough_prompt(self, when: datetime) -> SAMJournal:
        """A prompt that the retired passthrough sent to the Provider, which charged nothing."""
        path = f"/api/v1/prompts/passthrough/{self.provider.name}/"
        retval = self.entry(
            "Prompt",
            serialized_request(path, smarter_settings.environment_platform_domain),
            completion(300, 30),
            when,
            user_id=self.admin_user.pk,
        )
        return retval

    def plan(self) -> BackfillResult:
        """The plan of the test's entries."""
        return plan_backfill(SINCE)

    def test_usage_of(self):
        """The completion is found in an LLMClient's response, the cli's JSON body, and the passthrough's."""
        usage = usage_of(llmclient_response(10, 5))
        assert usage is not None
        self.assertEqual(
            (usage.model, usage.prompt_tokens, usage.completion_tokens, usage.total_tokens), (MODEL, 10, 5, 15)
        )
        body = '{"completion": {"usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3}}}'
        in_body = usage_of({"data": {"body": body}})
        assert in_body is not None
        self.assertEqual((in_body.model, in_body.total_tokens), ("", 3))
        self.assertIsNotNone(usage_of(completion(1, 1)))
        self.assertIsNone(usage_of({"data": {"usage": {"prompt_tokens": "1"}}}))
        self.assertIsNone(usage_of({"data": {"body": "{not json"}}))
        self.assertIsNone(usage_of(None))

    def test_a_workbench_prompt_is_the_prompting_users(self):
        entry = self.workbench_prompt(datetime(2031, 1, 2, 12, tzinfo=dt_timezone.utc))
        self.assertTrue(is_workbench_entry(entry, entry.request))  # type: ignore[arg-type]
        plans = {plan.journal_key: plan for plan in self.plan().planned}
        plan = plans[entry.key]
        self.assertTrue(plan.already_aggregated)
        expected = [
            self.provider.record_locator,
            self.llmclient.record_locator,
            self.non_admin_user_profile.record_locator,
            self.non_admin_user_profile.account.record_locator,
        ]
        self.assertEqual(plan.resource_locators, expected)
        self.assertEqual(plan.usage.total_tokens, 120)

    def test_a_deployed_prompt_is_the_owners(self):
        """A prompt of a deployed LLMClient, or one that an API key sent, is paid for by the LLMClient's owner."""
        anonymous = self.deployed_prompt(datetime(2031, 1, 3, 12, tzinfo=dt_timezone.utc))
        with_key = self.entry(
            "LLMClient",
            serialized_request("/api/v1/cli/prompt/x/", smarter_settings.environment_platform_domain),
            llmclient_response(5, 5),
            datetime(2031, 1, 3, 13, tzinfo=dt_timezone.utc),
            user_id=self.non_admin_user.pk,
            resource_locator=self.llmclient.record_locator,
            api_key_locator=self.api_key.record_locator,
        )
        plans = {plan.journal_key: plan for plan in self.plan().planned}
        owner = self.user_profile.record_locator
        self.assertIn(owner, plans[anonymous.key].resource_locators)
        self.assertIn(owner, plans[with_key.key].resource_locators)
        self.assertEqual(plans[with_key.key].resource_locators[-1], self.api_key.record_locator)

    def test_a_passthrough_prompt(self):
        """The passthrough's prompt is charged to the Provider it names, and its user; it was never counted."""
        entry = self.passthrough_prompt(datetime(2031, 1, 4, 12, tzinfo=dt_timezone.utc))
        plans = {plan.journal_key: plan for plan in self.plan().planned}
        plan = plans[entry.key]
        self.assertFalse(plan.already_aggregated)
        expected = [
            self.provider.record_locator,
            self.user_profile.record_locator,
            self.user_profile.account.record_locator,
        ]
        self.assertEqual(plan.resource_locators, expected)

    def test_skipped_entries(self):
        """Every entry that can't, or needn't, be charged is skipped, with its reason."""
        when = datetime(2031, 1, 5, 12, tzinfo=dt_timezone.utc)
        host = smarter_settings.environment_platform_domain
        self.entry(
            "Prompt",
            serialized_request("/api/v1/cli/prompt/x/", host),
            completion(1, 1),
            when,
            user_id=self.admin_user.pk,
        )
        self.entry("LLMClient", {}, llmclient_response(1, 1), when)
        self.entry("LLMClient", {}, {"data": {}}, when, resource_locator=self.llmclient.record_locator)
        deleted = f"llmclient-{LLMClient(id=999999999).hashed_id}"
        self.entry("LLMClient", {}, llmclient_response(1, 1), when, resource_locator=deleted)
        unknown = serialized_request("/api/v1/prompts/passthrough/no-such-provider/", host)
        self.entry("Prompt", unknown, completion(1, 1), when, user_id=self.admin_user.pk)
        self.entry("Prompt", serialized_request("/api/v1/prompts/passthrough/x/", host), completion(1, 1), when)
        self.entry("Prompt", {}, completion(1, 1), when, user_id=self.admin_user.pk)
        failed = self.entry("LLMClient", {}, llmclient_response(1, 1), when, status_code=HTTPStatus.TOO_MANY_REQUESTS)
        result = self.plan()
        self.assertEqual(result.planned, [])
        self.assertEqual(result.entries, 7)
        self.assertNotIn(failed.key, [plan.journal_key for plan in result.planned])
        expected = {
            "Prompt entry that isn't the passthrough's": 1,
            "LLMClient prompt without the LLMClient's locator": 1,
            "response has no token usage": 1,
            "LLMClient was deleted": 1,
            "the passthrough's Provider no longer exists": 1,
            "passthrough prompt whose user was deleted": 1,
            "Prompt entry without a path": 1,
        }
        self.assertEqual(dict(result.skipped), expected)

    def test_apply(self):
        """The charges are created at their entry's time, with its key; only the passthrough's are left to aggregate."""
        workbench = self.workbench_prompt(datetime(2031, 1, 6, 9, 30, tzinfo=dt_timezone.utc))
        passthrough = self.passthrough_prompt(datetime(2031, 1, 6, 10, tzinfo=dt_timezone.utc))
        result = self.plan()
        created = apply_backfill(result)
        self.assertEqual(created, 7)
        self.assertEqual(result.charges_created, 7)
        workbench_charges = Charge.objects.filter(journal_key=workbench.key)
        self.assertEqual(workbench_charges.count(), 4)
        for charge in workbench_charges:
            self.assertEqual(charge.created_at, workbench.created_at)
            self.assertIsNotNone(charge.aggregated_at)
            self.assertEqual(charge.charge_type, ChargeTypes.PROMPT_COMPLETION.value)
            self.assertEqual(charge.model, MODEL)
            self.assertEqual((charge.prompt_tokens, charge.completion_tokens, charge.total_tokens), (100, 20, 120))
        expected_cost = LLMPrices.cost_of(
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            provider=self.provider.name,
            model=MODEL,
            total_tokens=330,
            prompt_tokens=300,
            completion_tokens=30,
        )
        passthrough_charges = Charge.objects.filter(journal_key=passthrough.key)
        self.assertEqual(passthrough_charges.count(), 3)
        for charge in passthrough_charges:
            self.assertIsNone(charge.aggregated_at)
            self.assertAlmostEqual(float(charge.total_cost), float(expected_cost), places=6)
        # a second run finds every entry charged.
        again = self.plan()
        self.assertEqual(again.planned, [])
        self.assertEqual(again.skipped["already charged"], 2)
        self.assertEqual(apply_backfill(again), 0)

    def test_apply_attribution_only(self):
        """Without counting them in the totals, the passthrough's charges are created already aggregated."""
        passthrough = self.passthrough_prompt(datetime(2031, 1, 7, 10, tzinfo=dt_timezone.utc))
        apply_backfill(self.plan(), count_in_totals=False)
        aggregated = Charge.objects.filter(journal_key=passthrough.key, aggregated_at__isnull=False)
        self.assertEqual(aggregated.count(), 3)

    def test_an_entry_charged_since_it_was_planned(self):
        """Another run that charged an entry first is not doubled."""
        entry = self.deployed_prompt(datetime(2031, 1, 8, 10, tzinfo=dt_timezone.utc))
        result = self.plan()
        Charge.objects.create(
            resource_locator=self.provider.record_locator,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            prompt_tokens=1,
            completion_tokens=1,
            total_tokens=2,
            journal_key=entry.key,
        )
        self.assertEqual(apply_backfill(result), 0)
        self.assertEqual(Charge.objects.filter(journal_key=entry.key).count(), 1)
