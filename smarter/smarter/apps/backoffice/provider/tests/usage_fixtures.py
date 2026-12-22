"""
The charges of a test Provider's calls, for the tests of its usage reports.

:class:`ProviderUsageTestBase` creates a Provider, the LLMClient, Proxy and Guardrail that called it, users of two
accounts, a Smarter API key, and the charges of their calls in November 2026, as Smarter's producers write them: each
call is charged to the record locators that its producer lists, by :func:`~smarter.apps.core.account.tasks.billing.create_charge`,
with the key of the call's journal entry.
"""

import copy
from datetime import datetime
from datetime import timezone as dt_timezone
from decimal import Decimal
from typing import Optional

from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.guardrail.services.charges import charged_locators
from smarter.apps.backoffice.guardrail.services.strategies.clients import GuardrailUsage
from smarter.apps.backoffice.guardrail.tests.base_classes import GUARDRAIL_DEFAULTS
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.tests.base_classes import (
    TestProviderQueuedTasksMixin,
)
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.backoffice.proxy.services import budget_resource_locators
from smarter.apps.backoffice.proxy.tests.base_classes import TestProxyQueuedTasksMixin
from smarter.apps.core.account.models import (
    Account,
    AggregatedCharges,
    Charge,
    ChargeTypes,
    User,
    UserProfile,
)
from smarter.apps.core.account.tasks.billing import create_charge
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.context import new_journal_key
from smarter.apps.core.secret.models import Secret
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)

LUNA = "gpt-6-luna"
LUNA_MINI = "gpt-6-luna-mini"
UNPRICED = "test-unpriced-model"


class ProviderUsageTestBase(
    TestAccountMixin,
    TestLLMClientQueuedTasksMixin,
    TestProxyQueuedTasksMixin,
    TestProviderQueuedTasksMixin,
):
    """
    A Provider and its calls in November 2026 (UTC), with the charges that Smarter's producers write.

    The test account (A) has its admin (:attr:`user_profile`, a superuser), :attr:`staff_user_profile` (who
    administers the account, and owns :attr:`api_key`) and :attr:`non_admin_user_profile`. Another account (B) has
    :attr:`other_user_profile`. The calls:

    1. November 2nd, 12:00: the staff user prompts :attr:`llmclient` with :attr:`api_key`; 100 + 50 tokens, $0.15.
    2. November 3rd, 12:00: the non-admin sends a request through :attr:`proxy`; 200 + 100 tokens, $0.30.
    3. November 3rd, 13:00: :attr:`guardrail` screens the other user's prompt of :attr:`llmclient` with its own LLM
       call; 40 + 10 tokens, $0.05, :data:`LUNA_MINI`. Its source is the Guardrail, not the LLMClient.
    4. November 9th, 12:00: the other user prompts :attr:`llmclient`; 500 + 500 tokens of :data:`UNPRICED`, $0.
    5. October 31st, 23:00: the staff user prompts :attr:`llmclient` with :attr:`api_key`; 1 + 1 tokens, $0.50:
       outside November.

    And :class:`AggregatedCharges` of three unjournaled calls on November 5th, 900 tokens, $0.90, which only a
    superuser's unfiltered report counts.
    """

    provider: Provider
    provider_secret: Secret
    llmclient: LLMClient
    proxy: Proxy
    guardrail: Guardrail
    staff_user: User
    staff_user_profile: UserProfile
    other_user: User
    other_account: Account
    other_user_profile: UserProfile
    api_key: SmarterAuthToken
    journal_keys: list[str]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.journal_keys = []
        cls.staff_user, _, cls.staff_user_profile = mortal_user_factory(account=cls.account)
        cls.staff_user.is_staff = True
        cls.staff_user.save()
        cls.other_user, cls.other_account, cls.other_user_profile = mortal_user_factory()
        cls.provider_secret = Secret.objects.create(
            sharing="shared",
            user_profile=cls.user_profile,
            name=f"test_provider_usage_key_{cls.hash_suffix}",
            description="A fake provider's API key, for unit testing.",
            encrypted_value=Secret.encrypt("sk-test-provider-usage-not-a-real-key"),
        )
        cls.provider = Provider.objects.create(
            sharing="shared",
            name=f"test_provider_usage_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            description="A fake OpenAI-compatible provider, for unit testing.",
            base_url="https://api.example-llm.com/v1/",
            api_key=cls.provider_secret,
        )
        cls.llmclient = LLMClient.objects.create(
            sharing="shared",
            name=f"test_provider_usage_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            deployed=False,
        )
        cls.proxy = Proxy.objects.create(
            sharing="shared",
            name=f"test_provider_usage_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            provider=cls.provider,
            api_key_secret=cls.provider_secret,
            description="A Proxy of the test Provider, for unit testing.",
            allowed_paths=["chat/completions"],
        )
        cls.guardrail = Guardrail.objects.create(
            sharing="shared",
            name=f"test_provider_usage_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            **copy.deepcopy(GUARDRAIL_DEFAULTS),
        )
        cls.api_key, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user=cls.staff_user,
            user_profile=cls.staff_user_profile,
            name=f"test_provider_usage_{cls.hash_suffix}"[:50],
            description="A Smarter API key, for unit testing.",
            is_active=True,
        )
        cls.create_calls()

    @classmethod
    def tearDownClass(cls):
        try:
            Charge.objects.filter(journal_key__in=cls.journal_keys).delete()
            AggregatedCharges.objects.filter(resource_locator=cls.provider.record_locator).delete()
            SmarterAuthToken.objects.filter(pk=cls.api_key.pk).delete()
            Guardrail.objects.filter(pk=cls.guardrail.pk).delete()
            Proxy.objects.filter(pk=cls.proxy.pk).delete()
            LLMClient.objects.filter(pk=cls.llmclient.pk).delete()
            Provider.objects.filter(pk=cls.provider.pk).delete()
            Secret.objects.filter(pk=cls.provider_secret.pk).delete()
            factory_account_teardown(
                user=cls.other_user, account=cls.other_account, user_profile=cls.other_user_profile
            )
            factory_account_teardown(user=cls.staff_user, account=None, user_profile=cls.staff_user_profile)
        finally:
            super().tearDownClass()

    @classmethod
    def llmclient_locators(cls, user_profile: UserProfile, api_key: Optional[SmarterAuthToken] = None) -> list[str]:
        """
        What an LLMClient's model call is charged to, as the harness lists them.

        :param user_profile: The user who pays for the prompt.
        :param api_key: The Smarter API key that authenticated it, or None.
        :returns: The Provider's, the LLMClient's, the user's, the account's and the key's record locators.
        """
        retval = [cls.provider.record_locator, cls.llmclient.record_locator]
        retval.append(user_profile.record_locator)
        retval.append(user_profile.account.record_locator)
        if api_key is not None:
            retval.append(api_key.record_locator)
        return retval

    @classmethod
    def charge(
        cls,
        locators: list[str],
        when: datetime,
        prompt_tokens: int,
        completion_tokens: int,
        cost: str,
        model: str = LUNA,
    ) -> str:
        """
        Charge one call to each of its record locators, with the key of its journal entry, at a time in UTC.

        :param locators: What the call is charged to.
        :param when: The call's time, naive, in UTC.
        :param prompt_tokens: Its prompt tokens.
        :param completion_tokens: Its completion tokens.
        :param cost: Its cost, in USD.
        :param model: The model that answered.
        :returns: The call's journal key.
        """
        journal_key = new_journal_key()
        cls.journal_keys.append(journal_key)
        for resource_locator in locators:
            create_charge(
                resource_locator=resource_locator,
                charge_type=ChargeTypes.PROMPT_COMPLETION.value,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=prompt_tokens + completion_tokens,
                total_cost=cost,
                model=model,
                journal_key=journal_key,
            )
        # created_at is set on create: move it to the time of the call.
        created_at = when.replace(tzinfo=dt_timezone.utc)
        Charge.objects.filter(journal_key=journal_key).update(created_at=created_at)
        return journal_key

    @classmethod
    def create_calls(cls) -> None:
        """Charge the calls of the class's docstring."""
        staff_with_key = cls.llmclient_locators(cls.staff_user_profile, cls.api_key)
        cls.charge(staff_with_key, datetime(2026, 11, 2, 12), 100, 50, "0.15")
        through_proxy = budget_resource_locators(cls.proxy, cls.non_admin_user_profile)
        cls.charge(through_proxy, datetime(2026, 11, 3, 12), 200, 100, "0.30")
        usage = GuardrailUsage(
            provider=cls.provider.name,
            model=LUNA_MINI,
            prompt_tokens=40,
            completion_tokens=10,
            total_tokens=50,
            provider_locator=cls.provider.record_locator,
            guardrail_locator=cls.guardrail.record_locator,
        )
        guardrail_call = charged_locators(usage, cls.other_user_profile, cls.llmclient.record_locator)
        cls.charge(guardrail_call, datetime(2026, 11, 3, 13), 40, 10, "0.05", model=LUNA_MINI)
        other_prompt = cls.llmclient_locators(cls.other_user_profile)
        cls.charge(other_prompt, datetime(2026, 11, 9, 12), 500, 500, "0", model=UNPRICED)
        cls.charge(staff_with_key, datetime(2026, 10, 31, 23), 1, 1, "0.50")
        AggregatedCharges.objects.create(
            resource_locator=cls.provider.record_locator,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            year=2026,
            month=11,
            day=5,
            hour=10,
            records=3,
            prompt_tokens=600,
            completion_tokens=300,
            total_tokens=900,
            total_cost=Decimal("0.90"),
        )


__all__ = ["LUNA", "LUNA_MINI", "UNPRICED", "ProviderUsageTestBase"]
