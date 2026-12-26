"""
Provide an LLMClient, everything that its prompts use, and recorded prompts to the tests of the usage reports.

:class:`ResourceReportsTestBase` creates these once per class: an LLMClient served on a CustomDomain, the Providers of
its model and of its Guardrail, a Smarter API key, a plugin, an MCPClient, an Extension, a Vectorsearch of a
Vectorstore, and a user of each scope.

:meth:`ResourceReportsTestBase.record_prompt` leaves the rows that a real prompt leaves: its journal entry, a charge of
each LLM call to every resource that it used, with the entry's key, a guardrail check with an entry of its own, and a
charge of each tool call. The charges are made by the Celery task that a worker runs,
:func:`~smarter.apps.core.account.tasks.billing.create_charge`, called directly.

Every prompt is in May 2033, a month that no other test records into, and is deleted after the class.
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
    """Return a time in May 2033, in UTC."""
    return datetime(2033, 5, day, hour, tzinfo=dt_timezone.utc)


@dataclass
class Call:
    """
    One LLM call of a recorded prompt, with the tokens and the cost of each of its charges.

    A test creates one and passes it to :meth:`ResourceReportsTestBase.record_prompt` or
    :meth:`ResourceReportsTestBase.charge`, e.g. ``Call(200, 40, "0.02")``. ``cost`` is in USD, as a string, because it
    becomes a Decimal, and is charged to each resource that the call used. ``model`` is the LLM's name.
    """

    prompt_tokens: int
    completion_tokens: int
    cost: str = "0.01"
    model: str = MODEL

    @property
    def total_tokens(self) -> int:
        """The sum of the prompt and completion tokens."""
        return self.prompt_tokens + self.completion_tokens


@dataclass
class Prompt:
    """
    The keys and ids of the rows that :meth:`ResourceReportsTestBase.record_prompt` created for one prompt.

    A test uses them to find the prompt in a report, and :meth:`ResourceReportsTestBase.tearDownClass` to delete the
    rows.

    - ``key``: the key of the prompt's journal entry, or None if the journal was off.
    - ``guardrail_keys``: the keys of its guardrail checks' own entries.
    - ``charge_ids``: the ids of all of its charges.
    """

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
    Provide an LLMClient, the resources that its prompts use, and a user of each scope to the usage reports' tests.

    The scope decides whose prompts a report counts for a user:

    - the test account's admin user is a superuser, and sees every prompt;
    - :attr:`staff_user`, who isn't a superuser, administers the account and sees its prompts;
    - the non-admin user sees only their own prompts;
    - :attr:`other_user_profile` belongs to another account.

    The resources are class attributes, such as :attr:`llmclient`, :attr:`provider`, :attr:`guardrail`, :attr:`api_key`
    and :attr:`mcpclient`. A subclass calls :meth:`record_prompt` in its ``setUpClass()``, after
    ``super().setUpClass()``, to record the prompts that its reports count. The mixins keep the resources' own Celery
    tasks from reaching a worker.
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
        """Create an OpenAI-compatible Provider that is never called, and is deleted after the class."""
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
        Charge an LLM call, or a tool's, to some resources at a given time, as the worker's task does.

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
        Record a prompt of the LLMClient, with the rows that its harness leaves, to be deleted after the class.

        :param user_profile: The profile that sent the prompt, and pays for it.
        :param when: The prompt's time.
        :param calls: The prompt's LLM calls, each charged to the Provider, the LLMClient, the user, the account and the
            key.
        :param api_key: The Smarter API key that authenticated the prompt, or None.
        :param status: The prompt's HTTP status.
        :param guardrail_call: The Guardrail's check, journaled as an entry of its own and charged through the judge's
            Provider, or None.
        :param tools: The record locators of the tools that the first call called, each charged with its tokens.
        :param journaled: False for a prompt made while the journal was off: no entry, and charges without a key.
        :param thing: The entry's thing.
        :param command: The entry's command.
        :returns: The keys and ids of the rows that it created.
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
        """Record a Guardrail's check of a prompt as a journal entry of its own, and return the entry's key."""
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
