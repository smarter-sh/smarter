"""
Test harness for the proxy app.

The tests never call a real LLM provider, DNS, or Celery:

- :class:`FakeProvider` answers the Proxies' requests, with an :class:`httpx.MockTransport`
  that :func:`~smarter.apps.proxy.services.configure_transport` installs. Without it, the
  forwarder refuses to call a provider from the unit tests.
- :func:`~smarter.apps.proxy.services.host_addresses` is patched to return a public address.
- :func:`~smarter.apps.proxy.services.record_charges` and
  :func:`~smarter.apps.proxy.journal.journal_proxy_request`, as the forwarder calls them, are
  patched, so that no Celery task is queued.
- :class:`TestProxyQueuedTasksMixin` patches every task of :mod:`smarter.apps.proxy.tasks.queue`, e.g. the
  one that creates a custom host's DNS record and ingress, for every test class of :class:`ProxyTestBase`.
"""

import copy
import os
import uuid
from datetime import date, datetime
from datetime import timezone as dt_timezone
from decimal import Decimal
from typing import Any, Callable, Optional, Union
from unittest.mock import MagicMock, patch

import httpx
from asgiref.sync import async_to_sync
from django.http import StreamingHttpResponse

from smarter.apps.account.models import User, UserProfile
from smarter.apps.account.tests.factories import (
    factory_account_teardown,
    mortal_user_factory,
)
from smarter.apps.account.tests.mixins import TestAccountMixin
from smarter.apps.customdomain.models import CustomDomain, get_cached_verified_domains
from smarter.apps.infrastructure.services import InMemoryEmailService, configure_email
from smarter.apps.provider.models import Provider
from smarter.apps.proxy.models import (
    Proxy,
    ProxyReportDistributionList,
    ProxyRequestRecord,
)
from smarter.apps.proxy.services import configure_transport
from smarter.apps.proxy.tasks import queue
from smarter.apps.secret.models import Secret
from smarter.apps.secret.tests.factories import secret_factory
from smarter.common.utils import get_readonly_yaml_file
from smarter.lib import json
from smarter.lib.drf.models import SmarterAuthToken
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


# pylint: disable=too-many-arguments
def create_request_record(
    proxy: Proxy,
    user_profile: UserProfile,
    when: datetime,
    total_tokens: int,
    cost: str,
    status: int = 200,
    key_id: Optional[uuid.UUID] = None,
    key_name: str = "",
    model: str = "gpt-6-luna",
    path: str = "chat/completions",
) -> ProxyRequestRecord:
    """
    Record a request of a Proxy, at a time in UTC, as :func:`~smarter.apps.proxy.tasks.reports.usage.record_proxy_request`.

    would. The caller deletes it.

    :param proxy: The Proxy.
    :param user_profile: The caller.
    :param when: The request's time, naive, in UTC.
    :param total_tokens: Its tokens, half of them prompt tokens.
    :param cost: Its cost, in USD, e.g. ``"0.10"``.
    :param status: Its HTTP status.
    :param key_id: The key_id of the API key that sent it, or None.
    :param key_name: The key's name.
    :param model: The model that answered.
    :param path: Its path.
    :returns: The record.
    """
    record = ProxyRequestRecord.objects.create(
        proxy=proxy,
        account_id=user_profile.account_id,  # type: ignore[attr-defined]
        user_profile=user_profile,
        username=user_profile.user.username,
        key_id=key_id,
        key_name=key_name,
        method="POST",
        path=path,
        status=status,
        model=model,
        prompt_tokens=total_tokens // 2,
        completion_tokens=total_tokens - total_tokens // 2,
        total_tokens=total_tokens,
        cost=Decimal(cost),
    )
    # created_at is set on create: move it to the time of the test's request.
    created_at = when.replace(tzinfo=dt_timezone.utc)
    ProxyRequestRecord.objects.filter(pk=record.pk).update(created_at=created_at)
    record.created_at = created_at
    return record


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

    It patches ``delay`` and ``apply_async`` on every task that :mod:`smarter.apps.proxy.tasks.queue` holds, from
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
        cls._patchers = [
            patch("smarter.apps.proxy.services.host_addresses", return_value=[PUBLIC_ADDRESS]),
            patch("smarter.apps.proxy.services.record_charges", cls.record_charges),
            patch("smarter.apps.proxy.services.journal_proxy_request", cls.journal),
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

MONTH_END_KEY_ID = uuid.UUID("0c6f3a1e-6c5b-4b7e-9d2a-3e4f5a6b7c8d")


class MonthEndTestBase(ProxyTestBase):
    """
    The requests of one Proxy in March 2025, of two accounts, for the month-end report's tests, and an in-memory email.

    service.

    In March: the test account's admin's request with an API key on the 1st, at midnight; the non-admin's two, one
    of which failed, the second at the month's last minute; and another account's user's. Outside it: one on the
    last minute of February, and one at midnight on April 1st.
    """

    month_end_proxy: Proxy
    other_user: User
    other_account: object
    other_user_profile: UserProfile
    email: InMemoryEmailService

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.month_end_proxy = cls.create_proxy("test_month_end")
        cls.other_user, cls.other_account, cls.other_user_profile = mortal_user_factory()
        proxy = cls.month_end_proxy
        create_request_record(
            proxy, cls.user_profile, datetime(2025, 3, 1), 1000, "0.10", key_id=MONTH_END_KEY_ID, key_name="test_key"
        )
        create_request_record(proxy, cls.non_admin_user_profile, datetime(2025, 3, 15, 12), 200, "0.02")
        create_request_record(proxy, cls.non_admin_user_profile, datetime(2025, 3, 31, 23, 59), 0, "0", status=500)
        create_request_record(proxy, cls.other_user_profile, datetime(2025, 3, 10, 8), 5000, "0.50", model="gpt-6-sol")
        create_request_record(proxy, cls.user_profile, datetime(2025, 2, 28, 23, 59), 7000, "0.70")
        create_request_record(proxy, cls.user_profile, datetime(2025, 4, 1), 9000, "0.90")
        cls.email = InMemoryEmailService()
        configure_email(lambda: cls.email)

    @classmethod
    def tearDownClass(cls):
        configure_email(None)
        ProxyReportDistributionList.objects.filter(name__startswith="test_month_end").delete()
        ProxyRequestRecord.objects.filter(proxy=cls.month_end_proxy).delete()
        cls.month_end_proxy.delete()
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
