"""
Fixtures of the resource usage reports' tests: an LLMClient and everything that its prompts use, and its prompts.

:class:`ResourceReportsTestBase` creates, once per class, an LLMClient served on a CustomDomain, the Providers of its
model and of its Guardrail, a Smarter API key, a plugin, an MCPClient, an Extension, and a Vectorsearch of a
Vectorstore, and three users of each scope. :meth:`ResourceReportsTestBase.record_prompt` leaves a prompt as the LLMClient's harness does: its journal
entry, a charge of each LLM call to every resource that it used, with the entry's key, a guardrail's check with an
entry of its own, and a charge of each tool call. The charges are made by the task that the worker runs,
:func:`~smarter.apps.core.account.tasks.billing.create_charge`.

Every prompt is in May 2033, which no other test records into, and is deleted after the class.
"""

import copy
from dataclasses import dataclass, field
from datetime import date, datetime
from datetime import timezone as dt_timezone
from http import HTTPStatus
from typing import Optional

from django.db.models import Max

from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.guardrail.tests.base_classes import GUARDRAIL_DEFAULTS
from smarter.apps.backoffice.llmtool.models import Extension, PluginMeta
from smarter.apps.backoffice.llmtool.tests.base_classes import (
    TestLLMToolQueuedTasksMixin,
)
from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.apps.backoffice.mcpclient.tests.base_classes import (
    TestMCPClientQueuedTasksMixin,
)
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.provider.tests.base_classes import (
    TestProviderQueuedTasksMixin,
)
from smarter.apps.backoffice.vectorsearch.models import Vectorsearch
from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
from smarter.apps.core.account.models import Charge, ChargeTypes, User, UserProfile
from smarter.apps.core.account.tasks.billing import create_charge
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.tests.base_classes import (
    TestCustomDomainQueuedTasksMixin,
)
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.context import new_journal_key
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.core.secret.models import Secret
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)

START = date(2033, 5, 1)
"""The first day of the month of the test prompts."""
END = date(2033, 5, 31)
"""Its last day."""

MODEL = "gpt-6-luna"
"""The LLMClient's model."""
JUDGE_MODEL = "gpt-6-judge"
"""The Guardrail's model."""


def at(day: int, hour: int = 12) -> datetime:
    """A time in May 2033, in UTC."""
    return datetime(2033, 5, day, hour, tzinfo=dt_timezone.utc)


@dataclass
class Call:
    """An LLM call of a prompt: its tokens and its cost, per charge."""

    prompt_tokens: int
    completion_tokens: int
    cost: str = "0.01"
    model: str = MODEL

    @property
    def total_tokens(self) -> int:
        """Its tokens."""
        return self.prompt_tokens + self.completion_tokens


@dataclass
class Prompt:
    """What a test prompt left: its entry's key, its guardrail check's, and its charges' ids."""

    key: Optional[str]
    guardrail_keys: list[str] = field(default_factory=list)
    charge_ids: list[int] = field(default_factory=list)


class ResourceReportsTestBase(
    TestAccountMixin,
    TestProviderQueuedTasksMixin,
    TestLLMClientQueuedTasksMixin,
    TestLLMToolQueuedTasksMixin,
    TestMCPClientQueuedTasksMixin,
    TestCustomDomainQueuedTasksMixin,
):
    """
    An LLMClient, the resources that its prompts use, and a user of each scope.

    The test account's admin user is a superuser. :attr:`staff_user`, who is not, administers the account; the
    non-admin user sees their own prompts only; :attr:`other_user_profile` is in another account.
    """

    staff_user: User
    staff_user_profile: UserProfile
    other_user: User
    other_account: object
    other_user_profile: UserProfile
    secret: Secret
    provider: Provider
    judge_provider: Provider
    custom_domain: CustomDomain
    llmclient: LLMClient
    guardrail: Guardrail
    api_key: SmarterAuthToken
    plugin: PluginMeta
    mcpclient: MCPClient
    extension: Extension
    vectorstore: VectorstoreMeta
    vectorsearch: Vectorsearch
    prompts: list[Prompt]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        suffix = cls.hash_suffix
        cls.staff_user, _, cls.staff_user_profile = mortal_user_factory(account=cls.account)
        cls.staff_user.is_staff = True
        cls.staff_user.save()
        cls.other_user, cls.other_account, cls.other_user_profile = mortal_user_factory()
        cls.secret = Secret.objects.create(
            sharing="shared",
            user_profile=cls.user_profile,
            name=f"test_reports_{suffix}",
            description="A fake provider's API key, for unit testing.",
            encrypted_value=Secret.encrypt("sk-test-reports-not-a-real-key"),
        )
        cls.provider = cls.create_provider(f"test_reports_{suffix}")
        cls.judge_provider = cls.create_provider(f"test_reports_judge_{suffix}")
        cls.custom_domain = CustomDomain.objects.create(
            sharing="shared",
            user_profile=cls.user_profile,
            name=f"test_reports_{suffix}",
            domain_name=f"reports-{suffix}.example.org",
        )
        cls.llmclient = LLMClient.objects.create(
            sharing="shared",
            name=f"test_reports_{suffix}",
            user_profile=cls.user_profile,
            provider=cls.provider.name,
            custom_domain=cls.custom_domain,
        )
        cls.guardrail = Guardrail.objects.create(
            sharing="shared",
            name=f"test_reports_{suffix}",
            user_profile=cls.user_profile,
            **copy.deepcopy(GUARDRAIL_DEFAULTS),
        )
        cls.api_key, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user=cls.staff_user,
            user_profile=cls.staff_user_profile,
            name=f"test_reports_{suffix}"[:50],
            description="A Smarter API key, for unit testing.",
        )
        cls.plugin = PluginMeta.objects.create(
            sharing="shared",
            name=f"test_reports_{suffix}",
            plugin_class="static",
            version="1.0.0",
            user_profile=cls.user_profile,
        )
        cls.mcpclient = MCPClient.objects.create(
            sharing="shared",
            name=f"test_reports_{suffix}",
            user_profile=cls.user_profile,
            endpoint_url="https://mcp.example.com/mcp",
        )
        cls.extension = Extension.objects.create(slug=f"rpt-{suffix}"[:32], display_name="Test Reports")
        cls.vectorstore = VectorstoreMeta.objects.create(
            sharing="shared",
            name=f"test_reports_{suffix}",
            user_profile=cls.user_profile,
            embeddings_provider=cls.provider,
        )
        cls.vectorsearch = Vectorsearch.objects.create(
            sharing="shared", name=f"test_reports_{suffix}", user_profile=cls.user_profile, vectorstore=cls.vectorstore
        )
        cls.prompts = []

    @classmethod
    def tearDownClass(cls):
        try:
            for prompt in cls.prompts:
                Charge.objects.filter(id__in=prompt.charge_ids).delete()
                keys = list(prompt.guardrail_keys)
                if prompt.key is not None:
                    keys.append(prompt.key)
                SAMJournal.objects.filter(key__in=keys).delete()
            Vectorsearch.objects.filter(pk=cls.vectorsearch.pk).delete()
            VectorstoreMeta.objects.filter(pk=cls.vectorstore.pk).delete()
            Extension.objects.filter(pk=cls.extension.pk).delete()
            MCPClient.objects.filter(pk=cls.mcpclient.pk).delete()
            PluginMeta.objects.filter(pk=cls.plugin.pk).delete()
            SmarterAuthToken.objects.filter(pk=cls.api_key.pk).delete()
            Guardrail.objects.filter(pk=cls.guardrail.pk).delete()
            LLMClient.objects.filter(pk=cls.llmclient.pk).delete()
            CustomDomain.objects.filter(pk=cls.custom_domain.pk).delete()
            Provider.objects.filter(pk__in=[cls.provider.pk, cls.judge_provider.pk]).delete()
            Secret.objects.filter(pk=cls.secret.pk).delete()
            factory_account_teardown(
                user=cls.other_user, account=cls.other_account, user_profile=cls.other_user_profile  # type: ignore[arg-type]
            )
            factory_account_teardown(user=cls.staff_user, account=None, user_profile=cls.staff_user_profile)
        finally:
            super().tearDownClass()

    @classmethod
    def create_provider(cls, name: str) -> Provider:
        """A fake OpenAI-compatible Provider, deleted after the class."""
        retval = Provider.objects.create(
            sharing="shared",
            name=name,
            user_profile=cls.user_profile,
            description="A fake OpenAI-compatible provider, for unit testing.",
            base_url="https://api.example-llm.com/v1/",
            api_key=cls.secret,
            is_active=True,
        )
        return retval

    @classmethod
    def charge(
        cls,
        locators: list[str],
        call: Call,
        when: datetime,
        journal_key: Optional[str],
        charge_type: str = ChargeTypes.PROMPT_COMPLETION.value,
    ) -> list[int]:
        """
        Charge an LLM call, or a tool's, to some resources, at a time, as the worker's task does.

        :returns: The charges' ids.
        """
        last_id = Charge.objects.aggregate(last_id=Max("id"))["last_id"] or 0
        for locator in locators:
            create_charge(
                resource_locator=locator,
                charge_type=charge_type,
                prompt_tokens=call.prompt_tokens,
                completion_tokens=call.completion_tokens,
                total_tokens=call.total_tokens,
                total_cost=call.cost,
                model=call.model,
                journal_key=journal_key,
            )
        charges = Charge.objects.filter(id__gt=last_id, resource_locator__in=locators)
        # created_at is set on create: move it to the time of the test's prompt.
        charges.update(created_at=when)
        retval = list(charges.values_list("id", flat=True))
        return retval

    # pylint: disable=too-many-arguments,too-many-locals
    @classmethod
    def record_prompt(
        cls,
        user_profile: UserProfile,
        when: datetime,
        calls: tuple[Call, ...] = (Call(100, 20),),
        api_key: Optional[SmarterAuthToken] = None,
        status: int = HTTPStatus.OK,
        guardrail_call: Optional[Call] = None,
        tools: tuple[str, ...] = (),
        journaled: bool = True,
        thing: str = "LLMClient",
        command: str = "prompt",
    ) -> Prompt:
        """
        A prompt of the LLMClient, as its harness leaves it, deleted after the class.

        :param user_profile: Who sent it, and pays for it.
        :param when: Its time.
        :param calls: Its LLM calls, each charged to the Provider, the LLMClient, the user, the account and the key.
        :param api_key: The Smarter API key that authenticated it, or None.
        :param status: Its HTTP status.
        :param guardrail_call: The Guardrail's check, journaled as an entry of its own, charged through the judge's
            Provider, or None.
        :param tools: The record locators of the tools that the first call called, each charged with its tokens.
        :param journaled: False for a prompt made while the journal was off: no entry, and charges without a key.
        :param thing: The entry's thing.
        :param command: The entry's command.
        :returns: What it left.
        """
        key: Optional[str] = None
        api_key_locator = api_key.record_locator if api_key is not None else ""
        if journaled:
            key = new_journal_key()
            SAMJournal.objects.create_entry(
                key=key,
                created_at=when,
                user_id=user_profile.user_id,  # type: ignore[attr-defined]
                thing=thing,
                command=command,
                status_code=status,
                resource_locator=cls.llmclient.record_locator,
                api_key_locator=api_key_locator,
                request={"prompt": "a test prompt"},
                response={"status": status},
            )
        prompt = Prompt(key=key)
        payers = [user_profile.record_locator, user_profile.account.record_locator]
        if api_key is not None:
            payers.append(api_key.record_locator)
        for call in calls:
            locators = [cls.provider.record_locator, cls.llmclient.record_locator] + payers
            prompt.charge_ids += cls.charge(locators, call, when, key)
        for tool in tools:
            charge_type = ChargeTypes.TOOL.value
            if tool.startswith("pluginmeta-"):
                charge_type = ChargeTypes.PLUGIN.value
            prompt.charge_ids += cls.charge([tool], calls[0], when, key, charge_type)
        if guardrail_call is not None:
            guardrail_key = cls.record_guardrail_check(user_profile, when, api_key, journaled)
            if guardrail_key is not None:
                prompt.guardrail_keys.append(guardrail_key)
            locators = [cls.guardrail.record_locator, cls.judge_provider.record_locator, cls.llmclient.record_locator]
            prompt.charge_ids += cls.charge(locators + payers, guardrail_call, when, guardrail_key)
        cls.prompts.append(prompt)
        return prompt

    @classmethod
    def record_guardrail_check(
        cls, user_profile: UserProfile, when: datetime, api_key: Optional[SmarterAuthToken], journaled: bool
    ) -> Optional[str]:
        """A Guardrail's check of a prompt: its own journal entry.

        Returns its key.
        """
        if not journaled:
            return None
        key = new_journal_key()
        SAMJournal.objects.create_entry(
            key=key,
            created_at=when,
            user_id=user_profile.user_id,  # type: ignore[attr-defined]
            thing="Guardrail",
            command="prompt",
            status_code=HTTPStatus.OK,
            resource_locator=cls.guardrail.record_locator,
            api_key_locator=api_key.record_locator if api_key is not None else "",
            request={"check": "a test check"},
            response={"passed": True},
        )
        return key
