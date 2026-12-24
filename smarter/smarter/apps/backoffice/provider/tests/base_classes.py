"""
Base classes for the provider app's tests.

:class:`TestProviderQueuedTasksMixin` keeps every provider task from reaching a worker, for a whole test class.
:class:`FakeBillingApi` answers a provider's billing api (:mod:`smarter.apps.backoffice.provider.billing`), so that no test
sends a request to OpenAI or Anthropic.
"""

import copy
import os
from collections.abc import Generator
from contextlib import contextmanager
from typing import Optional, Union
from unittest.mock import MagicMock, patch

import httpx

from smarter.apps.backoffice.provider.tasks import queue
from smarter.common.utils import get_readonly_yaml_file
from smarter.lib import json
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase
from smarter.lib.unittest.queued_tasks import QueuedTasksPatcher, queued_calls

HERE = os.path.abspath(os.path.dirname(__file__))
DATA_PATH = os.path.join(HERE, "data")

REAL_HTTPX_CLIENT = httpx.Client
"""Httpx's own client, kept before a test patches it."""

FakeBillingAnswer = Union[httpx.Response, Exception]


def get_billing_data(filename: str) -> SmarterDictType:
    """
    Return the parsed contents of a yaml file of provider billing responses, in ./data.

    :param filename: The file's name, e.g. ``openai_billing.yaml``.
    :returns: A copy of its contents, which the caller may change.
    """
    path = os.path.join(DATA_PATH, filename)
    retval = copy.deepcopy(get_readonly_yaml_file(path))
    return retval


def billing_json_response(body: object, status: int = 200) -> httpx.Response:
    """
    A billing api's JSON response.

    :param body: The body.
    :param status: The HTTP status.
    :returns: The response.
    """
    content = json.dumps(body).encode()
    retval = httpx.Response(status, content=content, headers={"content-type": "application/json"})
    return retval


class FakeBillingApi:
    """
    A fake provider billing api: it records each request, and answers it with the next answer queued for its path.

    An answer is an :class:`httpx.Response`, or an exception to raise, e.g. :class:`httpx.ConnectError`. A path
    whose answers are used up, or that has none, answers 404. Use it with :func:`fake_billing_api`.
    """

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.answers: dict[str, list[FakeBillingAnswer]] = {}

    def queue(self, path: str, *answers: FakeBillingAnswer) -> None:
        """
        Queue answers for a path.

        :param path: The url's whole path, e.g. ``/v1/organization/costs``.
        :param answers: The answers, in order.
        """
        queued = self.answers.setdefault(path, [])
        queued.extend(answers)

    def handler(self, request: httpx.Request) -> httpx.Response:
        """Answer a request with the next answer of its path."""
        self.requests.append(request)
        queued = self.answers.get(request.url.path, [])
        if not queued:
            return billing_json_response({"error": {"message": "Not found."}}, status=404)
        answer = queued.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def requests_to(self, path: str) -> list[httpx.Request]:
        """
        The requests to a path, in order.

        :param path: The url's whole path.
        :returns: The requests.
        """
        retval = [request for request in self.requests if request.url.path == path]
        return retval


@contextmanager
def fake_billing_api(api: Optional[FakeBillingApi] = None) -> Generator[FakeBillingApi]:
    """
    Answer every httpx client's requests with a :class:`FakeBillingApi`, within the context.

    The billing readers create their own ``httpx.Client``; this gives each one the fake's transport, and keeps its
    base url, headers and timeout.

    :param api: The fake, or None for a new one.
    :returns: The fake.
    """
    fake = api or FakeBillingApi()
    transport = httpx.MockTransport(fake.handler)

    def client(**kwargs) -> httpx.Client:
        retval = REAL_HTTPX_CLIENT(transport=transport, **kwargs)
        return retval

    with patch.object(httpx, "Client", side_effect=client):
        yield fake


class TestProviderQueuedTasksMixin(SmarterTestBase):
    """
    Keep every provider task from reaching a worker, for a whole test class (ADR-030, rule 10).

    Creating a ProviderModel queues ``verify_provider_model``, and :meth:`Provider.verify` queues ``verify_provider``.
    Celery isn't eager in tests: unpatched, they run in a live worker, which writes verifications while the test
    deletes what it created. This mixin patches ``delay`` and ``apply_async`` on every task that
    :mod:`smarter.apps.backoffice.provider.tasks.queue` holds, from ``setUpClass`` to ``tearDownClass``, with
    :class:`~smarter.lib.unittest.queued_tasks.QueuedTasksPatcher`. :attr:`provider_tasks` holds a stand-in for
    each task, by its function's name, which :meth:`setUp` resets.

    List it last among a test class's bases, so that it comes just before :class:`SmarterTestBase`.
    """

    provider_tasks: dict[str, MagicMock]
    _provider_tasks_patcher: QueuedTasksPatcher

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._provider_tasks_patcher = QueuedTasksPatcher(queue)
        cls.provider_tasks = cls._provider_tasks_patcher.start()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._provider_tasks_patcher.stop()

    def setUp(self):
        """Forget the calls that the class's fixtures, or an earlier test, queued."""
        super().setUp()
        self.forget_provider_tasks()

    def forget_provider_tasks(self) -> None:
        """Forget every call recorded so far."""
        self._provider_tasks_patcher.forget()

    def provider_calls(self, name: str) -> list[SmarterDictType]:
        """
        Return the keyword arguments of each time a task was queued, whether with ``delay`` or ``apply_async``.

        :param name: The task's function's name, e.g. ``verify_provider``.
        :returns: The arguments of each call, in order.
        """
        calls = queued_calls(self.provider_tasks[name])
        return calls


__all__ = [
    "FakeBillingApi",
    "TestProviderQueuedTasksMixin",
    "billing_json_response",
    "fake_billing_api",
    "get_billing_data",
]
