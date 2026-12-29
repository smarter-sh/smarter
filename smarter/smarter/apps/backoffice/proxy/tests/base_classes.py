"""
Test harness for the proxy app.

The tests never call a real LLM provider, DNS, or Celery:

- :class:`FakeProvider` answers the Proxies' requests, with an :class:`httpx.MockTransport`
  that :func:`~smarter.apps.backoffice.proxy.services.transport.configure_transport` installs. Without it, the
  forwarder refuses to call a provider from the unit tests.
- :func:`~smarter.apps.backoffice.proxy.services.upstream_host.host_addresses` is patched to return a public address.
- :func:`~smarter.apps.backoffice.proxy.services.charges.record_charges`,
  :func:`~smarter.apps.backoffice.proxy.journal.journal_proxy_request` and
  :func:`~smarter.apps.backoffice.guardrail.services.charges.charge_guardrail_usage`, as the forwarder calls them, are
  patched, so that no Celery task is queued.
- :func:`~smarter.apps.core.journal.context.journal_is_enabled`, as the forwarder calls it, is patched to False, so that
  a request's journal key doesn't depend on the database's ``ENABLE_JOURNAL`` switch. A test turns it on with
  ``self.journal_enabled.return_value = True``.
- :func:`create_request` writes a request's journal entry and charges, as the forwarder leaves them, for the
  usage reports' tests.
- :class:`TestProxyQueuedTasksMixin` patches every task of :mod:`smarter.apps.backoffice.proxy.tasks.queue`, e.g. the
  one that creates a custom host's DNS record and ingress, for every test class of :class:`ProxyTestBase`.
"""

import copy
import os
from datetime import date, datetime
from datetime import timezone as dt_timezone
from typing import Any, Callable, Optional, Union
from unittest.mock import MagicMock, patch

import httpx
from asgiref.sync import async_to_sync
from django.db.models import Max
from django.http import StreamingHttpResponse

from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.proxy.journal import journal_proxy_request
from smarter.apps.backoffice.proxy.models import Proxy, ProxyReportDistributionList
from smarter.apps.backoffice.proxy.services import (
    Usage,
    budget_resource_locators,
    configure_transport,
)
from smarter.apps.backoffice.proxy.tasks import queue
from smarter.apps.core.account.models import Charge, ChargeTypes, User, UserProfile
from smarter.apps.core.account.tasks.billing import create_charge
from smarter.apps.core.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.customdomain.models import (
    CustomDomain,
    get_cached_verified_domains,
)
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.infrastructure.services import (
    InMemoryEmailService,
    configure_email,
)
from smarter.apps.core.journal.context import new_journal_key
from smarter.apps.core.journal.models import SAMJournal
from smarter.apps.core.journal.tasks.entries import (
    SAMJournalEntryRecord,
    write_journal_entry,
)
from smarter.apps.core.secret.models import Secret
from smarter.apps.core.secret.tests.factories import secret_factory
from smarter.common.utils import get_readonly_yaml_file
from smarter.lib import json
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueuedTasksPatcher, queued_calls

HERE = os.path.abspath(os.path.dirname(__file__))
DATA_PATH = os.path.join(HERE, "data")

PROVIDER_NAME = "test_proxy_provider"
SECRET_NAME = "test_proxy_api_key"
API_KEY = "sk-test-provider-api-key-0123456789"
BASE_URL = "https://api.example-llm.com/v1/"
PUBLIC_ADDRESS = "93.184.215.14"

FakeResponse = Union[httpx.Response, Callable[[httpx.Request], httpx.Response], Exception]


def get_data_path(filename: str) -> str:
    """Return the full path of a file in ./data."""
    return os.path.join(DATA_PATH, filename)


def get_test_data(filename: str) -> SmarterDictType:
    """Return the parsed contents of a yaml file in ./data."""
    return copy.deepcopy(get_readonly_yaml_file(get_data_path(filename)))


def get_test_text(filename: str) -> bytes:
    """Return the contents of a file in ./data."""
    with open(get_data_path(filename), "rb") as f:
        return f.read()


def create_charges(
    proxy: Proxy,
    user_profile: UserProfile,
    usage: Usage,
    cost: str,
    created_at: datetime,
    api_key: Optional[SmarterAuthToken] = None,
    journal_key: Optional[str] = None,
) -> list[int]:
    """
    Charge a request's tokens, as :func:`~smarter.apps.backoffice.proxy.services.charges.record_charges` does, at a time in UTC.

    One :class:`~smarter.apps.core.account.models.Charge` for each resource of
    :func:`~smarter.apps.backoffice.proxy.services.charges.budget_resource_locators`, written by the task that the worker runs,
    :func:`~smarter.apps.core.account.tasks.billing.create_charge`, with the request's journal key, or none for a
    request that wasn't journaled. The caller deletes them.

    :param proxy: The Proxy.
    :param user_profile: The caller.
    :param usage: The request's tokens and model.
    :param cost: The cost of each charge, in USD, e.g. ``"0.10"``.
    :param created_at: The charges' time.
    :param api_key: The Smarter API key that sent the request, or None.
    :param journal_key: The key of the request's journal entry, or None.
    :returns: The charges' ids.
    """
    locators = budget_resource_locators(proxy, user_profile, api_key)
    last_id = Charge.objects.aggregate(last_id=Max("id"))["last_id"] or 0
    for resource_locator in locators:
        create_charge(
            resource_locator=resource_locator,
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            total_tokens=usage.total_tokens,
            total_cost=cost,
            provider=proxy.provider.name,
            model=usage.model,
            journal_key=journal_key,
        )
    charges = Charge.objects.filter(id__gt=last_id, resource_locator__in=locators)
    if journal_key is None:
        charges = charges.filter(journal_key__isnull=True)
    else:
        charges = charges.filter(journal_key=journal_key)
    # created_at is set on create: move it to the time of the test's request.
    charges.update(created_at=created_at)
    retval = list(charges.values_list("id", flat=True))
    return retval


# pylint: disable=too-many-arguments
def create_request(
    proxy: Proxy,
    user_profile: UserProfile,
    when: datetime,
    total_tokens: int = 0,
    cost: str = "0",
    status: int = 200,
    api_key: Optional[SmarterAuthToken] = None,
    model: str = "gpt-6-luna",
    path: str = "chat/completions",
    elapsed: float = 0.5,
    key: Optional[str] = None,
) -> str:
    """
    A request of a Proxy, at a time in UTC, as the forwarder leaves it: its journal entry and its charges.

    The entry is the one that :func:`~smarter.apps.backoffice.proxy.journal.journal_proxy_request` queues, with the response
    document of :class:`~smarter.apps.backoffice.proxy.services.forwarder.ProxyForwarder`, saved by the journal's task,
    :func:`~smarter.apps.core.journal.tasks.entries.write_journal_entry`. A request with tokens is charged, with the entry's
    key: :func:`create_charges`. The caller deletes both, e.g. with :func:`delete_requests`.

    :param proxy: The Proxy.
    :param user_profile: The caller.
    :param when: The request's time, naive, in UTC.
    :param total_tokens: Its tokens, half of them prompt tokens; none for a request that no model answered.
    :param cost: The cost of each of its charges, in USD, e.g. ``"0.10"``.
    :param status: Its HTTP status.
    :param api_key: The Smarter API key that sent it, or None.
    :param model: The model that answered.
    :param path: Its path.
    :param elapsed: The seconds that it took.
    :param key: The entry's key, or None for a new one.
    :returns: The entry's key.
    """
    created_at = when.replace(tzinfo=dt_timezone.utc)
    journal_key = key or new_journal_key()
    usage: Optional[Usage] = None
    if total_tokens:
        prompt_tokens = total_tokens // 2
        completion_tokens = total_tokens - prompt_tokens
        usage = Usage(prompt_tokens, completion_tokens, total_tokens, model)
        create_charges(proxy, user_profile, usage, cost, created_at, api_key, journal_key)
    usage_document = None
    if usage is not None:
        usage_document = usage.as_dict()
    response: SmarterDictType = {
        "status": status,
        "elapsed": elapsed,
        "contentType": "application/json",
        "usage": usage_document,
    }
    api_key_locator = ""
    if api_key is not None:
        api_key_locator = api_key.record_locator
    records: list[SAMJournalEntryRecord] = []
    with (
        patch("smarter.lib.django.waffle.switch_is_active", return_value=True),
        patch("smarter.apps.backoffice.proxy.journal.queue_journal_entry", side_effect=records.append),
    ):
        journal_proxy_request(
            proxy,
            user_profile,
            "POST",
            path,
            status=status,
            response=response,
            key=journal_key,
            api_key_locator=api_key_locator,
        )
    # the entry's time is when the response was made: move it to the time of the test's request.
    record = records[0].model_copy(update={"created_at": created_at})
    write_journal_entry(record)
    return journal_key


def delete_requests(proxy: Proxy) -> None:
    """
    Delete a Proxy's journal entries, and the charges of their requests.

    :param proxy: The Proxy.
    """
    entries = SAMJournal.objects.filter(resource_locator=proxy.record_locator)
    keys = list(entries.values_list("key", flat=True))
    Charge.objects.filter(journal_key__in=keys).delete()
    entries.delete()


def json_response(data: Any, status: int = 200, headers: Optional[SmarterDictType] = None) -> httpx.Response:
    """A provider's JSON response."""
    return httpx.Response(
        status, content=json.dumps(data).encode(), headers={"content-type": "application/json", **(headers or {})}
    )


def read_stream(response: StreamingHttpResponse) -> bytes:
    """Read a streaming response's whole content, whether it is synchronous or asynchronous."""

    async def read() -> bytes:
        return b"".join([chunk async for chunk in response.streaming_content])  # type: ignore[union-attr]

    if response.is_async:
        return async_to_sync(read)()
    return b"".join(response.streaming_content)  # type: ignore[arg-type]


def sse_response(content: bytes, status: int = 200) -> httpx.Response:
    """A provider's server-sent event stream."""
    return httpx.Response(status, content=content, headers={"content-type": "text/event-stream"})


class FakeProvider:
    """
    A fake LLM provider: it records each request, and answers it with the next queued response.

    A queued response may be an :class:`httpx.Response`, a function of the request that returns
    one, or an exception to raise, e.g. :class:`httpx.ConnectError`. With none queued, it answers
    with an OpenAI-style chat completion.
    """

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.responses: list[FakeResponse] = []

    def reset(self) -> None:
        self.requests.clear()
        self.responses.clear()

    def queue(self, *responses: FakeResponse) -> None:
        self.responses.extend(responses)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        response = self.responses.pop(0) if self.responses else None
        if response is None:
            return json_response(get_test_data("responses.yaml")["openai_chat_completion"])
        if isinstance(response, Exception):
            raise response
        if callable(response):
            return response(request)
        return response

    @property
    def last_request(self) -> httpx.Request:
        return self.requests[-1]

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


def verify_custom_domain(custom_domain: CustomDomain) -> None:
    """
    Mark a CustomDomain verified, without the verification task, its signals or any DNS.

    :param custom_domain: The CustomDomain, which is updated in place too.
    """
    verified = CustomDomain.VerificationStatusChoices.VERIFIED
    CustomDomain.objects.filter(pk=custom_domain.pk).update(verification_status=verified)
    custom_domain.verification_status = verified
    get_cached_verified_domains.invalidate()  # type: ignore[attr-defined]


def delete_custom_domain(custom_domain: CustomDomain) -> None:
    """
    Delete a test's CustomDomain, without queueing the deletion of a ClusterIssuer, which a domain with a zone has.

    :param custom_domain: The CustomDomain.
    """
    rows = CustomDomain.objects.filter(pk=custom_domain.pk)
    rows.update(aws_hosted_zone_id="")
    rows.delete()


class TestProxyQueuedTasksMixin(SmarterTestBase):
    """
    Keep every proxy task from reaching a worker, for a whole test class (ADR-030, rule 10).

    It patches ``delay`` and ``apply_async`` on every task that :mod:`smarter.apps.backoffice.proxy.tasks.queue` holds, from
    ``setUpClass`` to ``tearDownClass``. :attr:`proxy_tasks` holds a stand-in for each task, by its function's
    name, which :meth:`setUp` resets. List it last among a test class's bases.
    """

    proxy_tasks: dict[str, MagicMock]
    _proxy_tasks_patcher: QueuedTasksPatcher

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._proxy_tasks_patcher = QueuedTasksPatcher(queue)
        cls.proxy_tasks = cls._proxy_tasks_patcher.start()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._proxy_tasks_patcher.stop()

    def setUp(self):
        """Forget the calls that the class's fixtures, or an earlier test, queued."""
        super().setUp()
        self.forget_proxy_tasks()

    def forget_proxy_tasks(self) -> None:
        """Forget every call recorded so far."""
        self._proxy_tasks_patcher.forget()

    def proxy_calls(self, name: str) -> list[SmarterDictType]:
        """
        Return the keyword arguments of each time a task was queued, whether with ``delay`` or ``apply_async``.

        :param name: The task's function's name, e.g. ``deploy_custom_host``.
        :returns: The arguments of each call, in order.
        """
        calls = queued_calls(self.proxy_tasks[name])
        return calls


class ProxyTestBase(TestAccountMixin, TestProxyQueuedTasksMixin):
    """
    Base class of the proxy app's tests.

    It creates a Provider, owned by the test account's admin user, with an API key Secret, and a
    :class:`FakeProvider` that answers every Proxy's requests.

    The test account's admin user is a superuser. :attr:`staff_user`, who is not, is the typical
    caller, whose API keys the tests create: Smarter only creates API keys for staff users.
    :attr:`non_admin_user` is neither.
    """

    staff_user: User
    staff_user_profile: UserProfile
    provider: Provider
    secret: Secret
    fake: FakeProvider
    record_charges: MagicMock
    journal: MagicMock
    charge_guardrail_usage: MagicMock
    journal_enabled: MagicMock
    _patchers: list

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.staff_user, _, cls.staff_user_profile = mortal_user_factory(account=cls.account)
        cls.staff_user.is_staff = True
        cls.staff_user.save()
        cls.secret = secret_factory(
            user_profile=cls.user_profile, name=SECRET_NAME, description="A fake provider's API key.", value=API_KEY
        )
        cls.provider = Provider.objects.create(
            sharing="shared",
            user_profile=cls.user_profile,
            name=PROVIDER_NAME,
            description="A fake OpenAI-compatible provider, for unit testing.",
            base_url=BASE_URL,
            api_key=cls.secret,
        )
        cls.fake = FakeProvider()
        configure_transport(cls.fake.transport)
        cls.record_charges = MagicMock()
        cls.journal = MagicMock()
        cls.charge_guardrail_usage = MagicMock()
        cls.journal_enabled = MagicMock(return_value=False)
        cls._patchers = [
            patch("smarter.apps.backoffice.proxy.services.upstream_host.host_addresses", return_value=[PUBLIC_ADDRESS]),
            patch("smarter.apps.backoffice.proxy.services.forwarder.record_charges", cls.record_charges),
            patch("smarter.apps.backoffice.proxy.services.forwarder.journal_proxy_request", cls.journal),
            patch(
                "smarter.apps.backoffice.proxy.services.forwarder.charge_guardrail_usage", cls.charge_guardrail_usage
            ),
            patch("smarter.apps.backoffice.proxy.services.forwarder.journal_is_enabled", cls.journal_enabled),
        ]
        for patcher in cls._patchers:
            patcher.start()

    @classmethod
    def tearDownClass(cls):
        for patcher in cls._patchers:
            patcher.stop()
        configure_transport(None)
        Proxy.objects.filter(user_profile__account=cls.account).delete()
        Provider.objects.filter(user_profile__account=cls.account).delete()
        Secret.objects.filter(user_profile__account=cls.account).delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.fake.reset()
        self.record_charges.reset_mock()
        self.journal.reset_mock()
        self.charge_guardrail_usage.reset_mock()
        self.journal_enabled.reset_mock()
        self.journal_enabled.return_value = False

    def custom_domain(self, domain_name: str, verified: bool = True, user_profile: Optional[UserProfile] = None):
        """
        Create a CustomDomain for one test, verified by default, which is deleted after it.

        :param domain_name: The domain, e.g. ``llm.proxy-test.example.org``.
        :param verified: Whether to mark it verified.
        :param user_profile: Its owner, by default the test account's admin.
        :returns: The CustomDomain.
        """
        custom_domain = CustomDomain.objects.create(
            user_profile=user_profile or self.user_profile,
            domain_name=domain_name,
            sharing="shared",
            aws_hosted_zone_id="ZPROXYTEST",
        )
        self.addCleanup(get_cached_verified_domains.invalidate)
        self.addCleanup(delete_custom_domain, custom_domain)
        if verified:
            verify_custom_domain(custom_domain)
        return custom_domain

    @classmethod
    def create_proxy(cls, name: str, user_profile: Optional[UserProfile] = None, **fields) -> Proxy:
        """Create a Proxy of the test Provider.

        The caller deletes it.
        """
        defaults = {
            "sharing": "shared",
            "provider": cls.provider,
            "api_key_secret": cls.secret,
            "description": f"{name}, for unit testing.",
            "allowed_paths": ["chat/completions", "embeddings", "models", "models/*"],
        }
        return Proxy.objects.create(name=name, user_profile=user_profile or cls.user_profile, **{**defaults, **fields})

    def proxy(self, name: str, user_profile: Optional[UserProfile] = None, **fields) -> Proxy:
        """Create a Proxy for one test, which is deleted after it."""
        proxy = self.create_proxy(name, user_profile=user_profile, **fields)
        self.addCleanup(Proxy.objects.filter(pk=proxy.pk).delete)
        return proxy

    def api_key(self, user_profile: Optional[UserProfile] = None, resource_scope: str = "") -> str:
        """
        A Smarter API key of a staff user, by default :attr:`staff_user`, for one test.

        :param user_profile: The key's owner.
        :param resource_scope: The record locator of the one resource that the key may call, or empty.
        :returns: The key's token.
        """
        user_profile = user_profile or self.staff_user_profile
        record, key = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=user_profile,
            name=f"test_proxy_{self._testMethodName}"[:50],
            user=user_profile.user,
            description="A Smarter API key, for unit testing.",
            is_active=True,
            resource_scope=resource_scope,
        )
        self.addCleanup(SmarterAuthToken.objects.filter(pk=record.pk).delete)
        return key


MONTH_END_MONTH = date(2025, 3, 1)
"""The month of the month-end tests' requests: a month that no other test records requests in."""

MONTH_END_KEY_NAME = "test_key"
"""The name of the Smarter API key that sent one of the month-end tests' requests."""


class MonthEndTestBase(ProxyTestBase):
    """
    The requests of one Proxy in March 2025, of two accounts, for the month-end report's tests, and an in-memory email.

    service.

    In March: the staff user's request with an API key on the 1st, at midnight; the non-admin's two, one of which
    failed, the second at the month's last minute; and another account's user's. Outside it: one on the last minute
    of February, and one at midnight on April 1st.
    """

    month_end_proxy: Proxy
    month_end_api_key: SmarterAuthToken
    other_user: User
    other_account: object
    other_user_profile: UserProfile
    email: InMemoryEmailService

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.month_end_proxy = cls.create_proxy("test_month_end")
        cls.other_user, cls.other_account, cls.other_user_profile = mortal_user_factory()
        cls.month_end_api_key, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=cls.staff_user_profile,
            user=cls.staff_user,
            name=MONTH_END_KEY_NAME,
            description="A Smarter API key, for unit testing.",
        )
        proxy = cls.month_end_proxy
        create_request(proxy, cls.staff_user_profile, datetime(2025, 3, 1), 1000, "0.10", api_key=cls.month_end_api_key)
        create_request(proxy, cls.non_admin_user_profile, datetime(2025, 3, 15, 12), 200, "0.02")
        create_request(proxy, cls.non_admin_user_profile, datetime(2025, 3, 31, 23, 59), status=500)
        create_request(proxy, cls.other_user_profile, datetime(2025, 3, 10, 8), 5000, "0.50", model="gpt-6-sol")
        create_request(proxy, cls.user_profile, datetime(2025, 2, 28, 23, 59), 7000, "0.70")
        create_request(proxy, cls.user_profile, datetime(2025, 4, 1), 9000, "0.90")
        cls.email = InMemoryEmailService()
        configure_email(lambda: cls.email)

    @classmethod
    def tearDownClass(cls):
        configure_email(None)
        ProxyReportDistributionList.objects.filter(name__startswith="test_month_end").delete()
        delete_requests(cls.month_end_proxy)
        cls.month_end_proxy.delete()
        SmarterAuthToken.objects.filter(pk=cls.month_end_api_key.pk).delete()
        factory_account_teardown(user=cls.other_user, account=cls.other_account, user_profile=cls.other_user_profile)  # type: ignore[arg-type]
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.email.outbox.clear()

    def distribution_list(
        self, name: str, recipients: str = "ann@example.com\nbob@example.com", **fields
    ) -> ProxyReportDistributionList:
        """
        Create a distribution list for one test, which is deleted after it.

        :param name: Its name, after ``test_month_end_``.
        :param recipients: Its recipients.
        :param fields: Its other fields, e.g. ``account``.
        :returns: The list.
        """
        distribution_list = ProxyReportDistributionList.objects.create(
            name=f"test_month_end_{name}", recipients=recipients, **fields
        )
        self.addCleanup(ProxyReportDistributionList.objects.filter(pk=distribution_list.pk).delete)
        return distribution_list
