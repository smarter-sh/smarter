"""
Test :mod:`smarter.apps.backoffice.provider.egress`: where a request to a Provider's API is sent from (ADR-038, decision 1).

A built-in Provider's host, or an LLMHost's, is called by the app; any other host through the tool runner. The tests
send real OpenAI SDK requests through :class:`ProviderTransport`: those that the app sends reach an
:class:`httpx.MockTransport`, and those that the tool runner sends reach the fake web host that stands in for
``requests`` in :mod:`smarter.apps.backoffice.llmtool.plugin.safe_http`.
"""

import os
import re
from pathlib import Path
from unittest import mock

import httpx
import openai
from openai.types.chat import ChatCompletionMessageParam

from smarter.apps.backoffice.llmtool.plugin.tests.base_classes import (
    SAFE_HTTP_DNS_PATCH,
    FakeWebHost,
    mock_web_host,
    resolves_to,
)
from smarter.apps.backoffice.llmtool.tasks.tool_calls import run_tool_call
from smarter.apps.backoffice.provider import egress
from smarter.apps.backoffice.provider.const import BUILTIN_PROVIDER_HOSTS
from smarter.lib import json
from smarter.lib.openai.messages import user_message
from smarter.lib.openai.model_quirks import rejected_parameter
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase

HERE = Path(__file__).parent
INITIALIZE_PROVIDERS_PATH = HERE.parent / "management" / "commands" / "initialize_providers.py"

CUSTOM_BASE_URL = "https://llm.example.com/v1/"
CUSTOM_COMPLETIONS_URL = CUSTOM_BASE_URL + "chat/completions"
BUILTIN_BASE_URL = "https://api.openai.com/v1/"
LLMHOST_HOST = "llmhost-12-llama.smarter.svc.cluster.local"
REAL_LLMHOST_HOSTS = egress.llmhost_hosts
"""The real llmhost_hosts, read when this module loads, before setUp patches the module's name for it."""
API_KEY = "sk-test-egress-api-key-0123456789"
MESSAGES: list[ChatCompletionMessageParam] = [user_message("Hello")]
RUNNER_SETTINGS_PATCH = "smarter.apps.backoffice.llmtool.runner.runner.smarter_settings"


def eager_apply_async(args, **kwargs):
    """Run the tool worker's task here, as Celery would there, and return its EagerResult."""
    return run_tool_call.apply(args=args)


class TestEgress(SmarterTestBase):
    """Test the rule, the transport, and the clients that use it."""

    completion: SmarterDictType
    rejected_temperature: SmarterDictType
    stream: str

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        data = cls.get_readonly_yaml_file(os.path.join(HERE, "data", "egress.yaml"))
        assert isinstance(data, dict)
        cls.completion = data["chat_completion"]
        cls.rejected_temperature = data["rejected_temperature"]
        cls.stream = data["chat_completion_stream"]

    def setUp(self):
        super().setUp()
        # no LLMHost, unless a test says so.
        patcher = mock.patch.object(egress, "llmhost_hosts", return_value=set())
        self.llmhost_hosts = patcher.start()
        self.addCleanup(patcher.stop)
        self.direct_requests: list[httpx.Request] = []

    def direct_transport(self) -> httpx.MockTransport:
        """A stand-in for the network, for the requests that the app sends itself."""

        def handler(request: httpx.Request) -> httpx.Response:
            self.direct_requests.append(request)
            return httpx.Response(200, json=self.completion)

        return httpx.MockTransport(handler)

    def client(self, base_url: str) -> openai.OpenAI:
        """An OpenAI SDK client for a Provider at base_url, with ProviderTransport, and no retries."""
        http_client = httpx.Client(transport=egress.ProviderTransport(direct=self.direct_transport()), trust_env=False)
        self.addCleanup(http_client.close)
        client = openai.OpenAI(base_url=base_url, api_key=API_KEY, http_client=http_client, max_retries=0)
        return client

    def custom_host(self) -> FakeWebHost:
        """A fake custom Provider that answers a chat completion."""
        host = FakeWebHost()
        # requests decodes a gzipped body itself, and the header stays: the transport must drop it.
        headers = {"Content-Type": "application/json", "Content-Encoding": "gzip", "X-Request-Id": "r-1"}
        host.add(CUSTOM_COMPLETIONS_URL, json.dumps(self.completion).encode("utf-8"), headers=headers)
        return host

    # --- the rule -----------------------------------------------------------------------------------------------
    def test_builtin_hosts_are_the_builtin_providers(self):
        """Every Provider that initialize_providers creates has a base_url at a built-in host, which the app calls."""
        source = INITIALIZE_PROVIDERS_PATH.read_text(encoding="utf-8")
        base_urls = re.findall(r'"base_url": "([^"]+)"', source)
        self.assertGreater(len(base_urls), 5)
        for base_url in base_urls:
            with self.subTest(base_url=base_url):
                self.assertTrue(egress.runs_in_process(base_url))

    def test_runs_in_process(self):
        """Built-in hosts and LLMHosts run in the app; every other host, a lookalike included, doesn't."""
        for host in BUILTIN_PROVIDER_HOSTS:
            self.assertTrue(egress.runs_in_process(f"https://{host}/v1/chat/completions"))
        self.assertTrue(egress.runs_in_process("https://API.OpenAI.com/v1/"))
        self.assertFalse(egress.runs_in_process(CUSTOM_COMPLETIONS_URL))
        self.assertFalse(egress.runs_in_process("https://api.openai.com.example.com/v1/"))
        self.assertFalse(egress.runs_in_process("http://smarter-mariadb.smarter.svc.cluster.local:3306/"))
        self.assertFalse(egress.runs_in_process("not a url"))
        self.llmhost_hosts.return_value = {LLMHOST_HOST}
        self.assertTrue(egress.runs_in_process(f"http://{LLMHOST_HOST}/v1/chat/completions"))

    def test_llmhost_hosts(self):
        """
        The hosts of the LLMHosts' endpoints; none when the LLMHost app isn't installed.

        :data:`REAL_LLMHOST_HOSTS` is the function itself: setUp patched only the module's name for it.
        """
        model = mock.MagicMock()
        model.objects.exclude.return_value.values_list.return_value = [
            f"http://{LLMHOST_HOST.upper()}/v1",
            "not a url",
        ]
        with mock.patch.object(egress.apps, "get_model", return_value=model):
            self.assertEqual(REAL_LLMHOST_HOSTS(), {LLMHOST_HOST})
        with mock.patch.object(egress.apps, "get_model", side_effect=LookupError("llmhost")):
            self.assertEqual(REAL_LLMHOST_HOSTS(), set())

    def test_llmhost_hosts_reads_the_database(self):
        """With no LLMHost that has an endpoint, there is no host: the query runs against the real model."""
        hosts = REAL_LLMHOST_HOSTS()
        self.assertIsInstance(hosts, set)

    def test_request_timeout(self):
        """A request's read timeout, or the SDK's default when it names none."""
        request = httpx.Request("POST", CUSTOM_COMPLETIONS_URL, extensions={"timeout": {"read": 42.0}})
        self.assertEqual(egress.request_timeout(request), 42.0)
        self.assertEqual(
            egress.request_timeout(httpx.Request("GET", CUSTOM_COMPLETIONS_URL)), egress.REMOTE_DEFAULT_TIMEOUT
        )
        request = httpx.Request("GET", CUSTOM_COMPLETIONS_URL, extensions={"timeout": {"read": None}})
        self.assertEqual(egress.request_timeout(request), egress.REMOTE_DEFAULT_TIMEOUT)

    # --- the transport ------------------------------------------------------------------------------------------
    def test_builtin_host_is_called_by_the_app(self):
        """A built-in Provider's request goes to the network from the app, not to the tool runner."""
        with mock.patch.object(egress, "fetch_with_runner", side_effect=AssertionError("not the runner")):
            response = self.client(BUILTIN_BASE_URL).chat.completions.create(model="gpt-test", messages=MESSAGES)
        self.assertEqual(response.choices[0].message.content, "Hello from a custom provider.")
        self.assertEqual(len(self.direct_requests), 1)
        self.assertEqual(self.direct_requests[0].headers["authorization"], f"Bearer {API_KEY}")

    def test_llmhost_is_called_by_the_app(self):
        """An LLMHost, in the cluster, is called from the app: the tool worker can't reach it."""
        self.llmhost_hosts.return_value = {LLMHOST_HOST}
        with mock.patch.object(egress, "fetch_with_runner", side_effect=AssertionError("not the runner")):
            self.client(f"http://{LLMHOST_HOST}/v1/").chat.completions.create(model="llama", messages=MESSAGES)
        self.assertEqual(len(self.direct_requests), 1)

    def test_custom_host_goes_through_the_runner(self):
        """A custom Provider's request goes through the tool runner, its body and api key as the SDK sent them."""
        host = self.custom_host()
        with mock_web_host(host):
            response = self.client(CUSTOM_BASE_URL).chat.completions.create(
                model="custom-model-1", messages=MESSAGES, timeout=30
            )
        self.assertEqual(response.choices[0].message.content, "Hello from a custom provider.")
        self.assertEqual(response.usage.total_tokens, 11)  # type: ignore[union-attr]
        self.assertEqual(self.direct_requests, [])
        self.assertEqual(host.requested, [CUSTOM_COMPLETIONS_URL])
        call = host.calls[0]
        self.assertEqual(call["method"], "POST")
        self.assertEqual(json.loads(call["data"]), {"model": "custom-model-1", "messages": MESSAGES})
        self.assertEqual(call["json"], None)
        self.assertEqual(call["timeout"], 30)
        sent_headers = {name.lower(): value for name, value in call["headers"].items()}
        self.assertEqual(sent_headers["authorization"], f"Bearer {API_KEY}")
        self.assertEqual(sent_headers["content-type"], "application/json")
        for dropped in ("host", "content-length", "accept-encoding", "connection"):
            self.assertNotIn(dropped, sent_headers)

    def test_custom_host_keeps_its_response_headers(self):
        """The response's own headers come back, but for those that described the encoded body."""
        with mock_web_host(self.custom_host()):
            raw = self.client(CUSTOM_BASE_URL).chat.completions.with_raw_response.create(
                model="custom-model-1", messages=MESSAGES
            )
        self.assertEqual(raw.headers["x-request-id"], "r-1")
        self.assertNotIn("content-encoding", raw.headers)

    def test_provider_error_is_the_sdk_error(self):
        """A provider's 400 comes back as it is, so the harness learns from it as it does from a built-in provider."""
        host = FakeWebHost()
        host.add_json(CUSTOM_COMPLETIONS_URL, self.rejected_temperature, status_code=400)
        with mock_web_host(host):
            with self.assertRaises(openai.BadRequestError) as context:
                self.client(CUSTOM_BASE_URL).chat.completions.create(
                    model="custom-model-1", messages=MESSAGES, temperature=0.5
                )
        self.assertEqual(rejected_parameter(context.exception), "temperature")

    def test_private_host_is_refused(self):
        """A custom host with a private address is refused by the tool runner, as the SDK's connection error."""
        with mock_web_host() as host, mock.patch(SAFE_HTTP_DNS_PATCH, side_effect=resolves_to("10.0.0.5")):
            with self.assertRaises(openai.APIConnectionError):
                self.client(CUSTOM_BASE_URL).chat.completions.create(model="custom-model-1", messages=MESSAGES)
        self.assertEqual(host.requested, [])

    def test_stream_arrives_whole(self):
        """A streamed response through the tool runner arrives at once, and the SDK reads every event of it."""
        host = FakeWebHost()
        host.add(CUSTOM_COMPLETIONS_URL, self.stream.encode("utf-8"), headers={"Content-Type": "text/event-stream"})
        with mock_web_host(host):
            stream = self.client(CUSTOM_BASE_URL).chat.completions.create(
                model="custom-model-1", messages=MESSAGES, stream=True
            )
            text = ""
            for chunk in stream:
                text += chunk.choices[0].delta.content or ""
        self.assertEqual(text, "Hello")

    def test_remote_round_trip(self):
        """Through the remote runner, as the tool worker runs it, the request's bytes and the response survive JSON."""
        with (
            mock.patch(RUNNER_SETTINGS_PATCH) as settings,
            mock.patch.object(run_tool_call, "apply_async", side_effect=eager_apply_async) as apply_async,
            mock_web_host(self.custom_host()) as host,
        ):
            settings.app_llmtool_tool_runner = "remote"
            settings.app_tools_tasks_celery_task_queue = "tools_celery_task_queue"
            response = self.client(CUSTOM_BASE_URL).chat.completions.create(model="custom-model-1", messages=MESSAGES)
        self.assertEqual(response.choices[0].message.content, "Hello from a custom provider.")
        self.assertEqual(apply_async.call_args.kwargs["queue"], "tools_celery_task_queue")
        self.assertEqual(json.loads(host.calls[0]["data"])["model"], "custom-model-1")

    def test_close(self):
        """Closing the transport closes the client of the app's own requests."""
        transport = egress.ProviderTransport()
        transport.close()
        self.assertTrue(transport.direct.is_closed)

    # --- the clients --------------------------------------------------------------------------------------------
    def test_provider_http_client(self):
        """One client per process, with ProviderTransport, that leaves the environment's proxy to the transport."""
        client = egress.provider_http_client()
        self.assertIs(egress.provider_http_client(), client)
        self.assertIsInstance(client._transport, egress.ProviderTransport)  # pylint: disable=protected-access
        self.assertFalse(client.trust_env)
        self.assertTrue(client._transport.direct.trust_env)  # type: ignore[attr-defined]  # pylint: disable=protected-access

    def test_configure_openai_module(self):
        """The SDK's module-level client gets the Provider's base url and api key, and the provider client."""
        saved = (openai.http_client, openai.base_url, openai.api_key)

        def restore():
            openai.http_client, openai.base_url, openai.api_key = saved

        self.addCleanup(restore)
        egress.configure_openai_module(CUSTOM_BASE_URL, API_KEY)
        self.assertIs(openai.http_client, egress.provider_http_client())
        self.assertEqual(str(openai.base_url), CUSTOM_BASE_URL)
        self.assertEqual(openai.api_key, API_KEY)
