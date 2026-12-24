"""
Test a Proxy's guardrails, :mod:`smarter.apps.backoffice.proxy.guardrails.screen`, end to end.

Each request is sent to the passthrough api, ``/api/v1/proxy/<name>/<path>``, as each provider's SDK sends it, with
the requests and answers of ``data/guardrails.yaml``, and the fake provider of :class:`ProxyTestBase`.
"""

import copy
from http import HTTPStatus
from types import SimpleNamespace
from typing import Optional

from django.http import StreamingHttpResponse
from django.test import Client
from django.urls import reverse

from smarter.apps.backoffice.guardrail.contract.models import GuardrailApiEvent
from smarter.apps.backoffice.guardrail.models import Guardrail, GuardrailEvent
from smarter.apps.backoffice.guardrail.services.strategies.clients import record_usage
from smarter.apps.backoffice.guardrail.services.text_extraction import read_segment
from smarter.apps.backoffice.guardrail.tests.base_classes import (
    GUARDRAIL_DEFAULTS,
    FakeGuardrailClient,
    fake_client,
)
from smarter.apps.backoffice.proxy.api.v1.urls import ProxyApiV1ReverseViews as Names
from smarter.apps.backoffice.proxy.guardrails.formats import (
    ApiFamily,
    parse_sse,
    stream_slots,
    vendor_error,
)
from smarter.apps.backoffice.proxy.models import Proxy, ProxyGuardrails
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.lib import json
from smarter.lib.openai.messages import user_message
from smarter.lib.typing import SmarterDictType

from .base_classes import (
    ProxyTestBase,
    get_test_data,
    get_test_text,
    json_response,
    read_stream,
    sse_response,
)

PROXY_NAME = "test_guardrails_proxy"
QUESTION = "Is secret-1234 a forbidden word?"
ANSWER = "Your key is secret-1234, a forbidden thing."
REDACTED_QUESTION = "Is [REDACTED] a forbidden word?"
REDACTED_ANSWER = "Your key is [REDACTED], a forbidden thing."
INPUT_MESSAGE = "Blocked by the input guardrail."
OUTPUT_MESSAGE = "Blocked by the output guardrail."
JUDGE_PROVIDER = "test_judge_provider"


class MeteredJudgeClient(FakeGuardrailClient):
    """A fake judge that reports its tokens, as :class:`ProviderGuardrailClient` does."""

    def judge(self, prompt: str, *, model: str, temperature: float = 0.0):
        usage = SimpleNamespace(prompt_tokens=50, completion_tokens=5, total_tokens=55)
        record_usage(JUDGE_PROVIDER, model, usage)
        return super().judge(prompt, model=model, temperature=temperature)


class TestProxyGuardrailScreen(ProxyTestBase):
    """Test the guardrails of a Proxy, on each API family, streamed and not."""

    test_proxy: Proxy
    families: dict[str, SmarterDictType]
    input_block: Guardrail
    input_redact: Guardrail
    output_block: Guardrail
    output_redact: Guardrail

    @classmethod
    def guardrail(cls, name: str, **fields) -> Guardrail:
        """Create a Guardrail of the test account's admin, which the class deletes."""
        data = {**copy.deepcopy(GUARDRAIL_DEFAULTS), **fields}
        return Guardrail.objects.create(name=name, user_profile=cls.user_profile, **data)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.test_proxy = cls.create_proxy(PROXY_NAME, allowed_paths=[])
        cls.families = get_test_data("guardrails.yaml")["families"]
        cls.input_block = cls.guardrail("test_proxy_input_block", message=INPUT_MESSAGE)
        cls.input_redact = cls.guardrail(
            "test_proxy_input_redact",
            strategy="regex",
            pattern=r"secret-\d+",
            config={},
            action="redact",
            replacement="[REDACTED]",
        )
        cls.output_block = cls.guardrail("test_proxy_output_block", stage="output", message=OUTPUT_MESSAGE)
        cls.output_redact = cls.guardrail(
            "test_proxy_output_redact",
            stage="output",
            strategy="regex",
            pattern=r"secret-\d+",
            config={},
            action="redact",
            replacement="[REDACTED]",
        )

    @classmethod
    def tearDownClass(cls):
        guardrails = Guardrail.objects.filter(user_profile=cls.user_profile, name__startswith="test_proxy_")
        GuardrailEvent.objects.filter(guardrail__in=guardrails).delete()
        GuardrailEvent.objects.filter(proxy=cls.test_proxy).delete()
        guardrails.delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.key = self.api_key()

    def link(self, *guardrails: Guardrail) -> None:
        """Add guardrails to the Proxy's spec.guardrails, for one test."""
        for guardrail in guardrails:
            link = ProxyGuardrails.objects.create(proxy=self.test_proxy, guardrail=guardrail)
            self.addCleanup(ProxyGuardrails.objects.filter(pk=link.pk).delete)

    def post(self, name: str, stream: bool = False, data: Optional[SmarterDictType] = None):
        """
        Send a family's request to the Proxy, with the staff user's Smarter API key, as the family's SDK does.

        :param name: The family.
        :param stream: Whether to ask for a stream, at the family's stream path for Gemini.
        :param data: The request, by default the family's.
        :returns: The response.
        """
        family = self.families[name]
        path = family["path"]
        body = copy.deepcopy(data or family["request"])
        if stream:
            path = family.get("stream_path", path)
            if ApiFamily(name) != ApiFamily.GEMINI:
                body["stream"] = True
        url = reverse(f"{Names.namespace}:{Names.passthrough}", kwargs={"name": PROXY_NAME, "path": path})
        if stream and ApiFamily(name) == ApiFamily.GEMINI:
            url += "?alt=sse"
        response = self.client.post(
            url, data=json.dumps(body), content_type="application/json", HTTP_X_API_KEY=self.key
        )
        return response

    def content(self, response) -> bytes:
        """A response's body, streamed or not."""
        if isinstance(response, StreamingHttpResponse):
            return read_stream(response)
        return response.content

    def key_id(self):
        """The key_id of the test's Smarter API key."""
        name = f"test_proxy_{self._testMethodName}"[:50]
        record = SmarterAuthToken.objects.get(user_profile=self.staff_user_profile, name=name)
        return record.key_id

    def last_event(self, guardrail: Guardrail) -> GuardrailEvent:
        """The guardrail's latest event."""
        event = GuardrailEvent.objects.filter(guardrail=guardrail).order_by("-id").first()
        self.assertIsNotNone(event)
        return event  # type: ignore[return-value]

    ###########################################################################
    # Requests
    ###########################################################################
    def test_input_block(self):
        """A blocked request never reaches the provider, costs nothing, and is refused in the family's own format."""
        self.link(self.input_block)
        for name in self.families:
            with self.subTest(family=name):
                self.fake.reset()
                self.record_charges.reset_mock()
                response = self.post(name)
                self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, response.content)
                self.assertEqual(json.loads(response.content), vendor_error(ApiFamily(name), INPUT_MESSAGE))
                self.assertEqual(self.fake.requests, [])
                self.record_charges.assert_not_called()
                self.assertEqual(self.journal.call_args.kwargs["status"], HTTPStatus.BAD_REQUEST)
                event = self.last_event(self.input_block)
                self.assertEqual((event.proxy, event.stage, event.disposition), (self.test_proxy, "input", "blocked"))
                self.assertEqual(event.account, self.staff_user_profile.account)
                self.assertEqual(event.key_id, self.key_id())
                self.assertIsNone(event.llmclient)
                self.assertEqual(GuardrailApiEvent.from_model(event).proxy, PROXY_NAME)

    def test_input_redact(self):
        """A redaction is written into the request that is sent, and the earlier turns are left as they were."""
        self.link(self.input_redact)
        for name, family in self.families.items():
            with self.subTest(family=name):
                response = self.post(name)
                self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
                sent = json.loads(self.fake.last_request.content)
                self.assertEqual(read_segment(sent, family["request_paths"][0]), REDACTED_QUESTION)
                self.assertNotIn("secret-1234", json.dumps(sent))
                if name != ApiFamily.OPENAI_COMPLETIONS.value:
                    self.assertIn("secret-0000", json.dumps(sent))
                event = self.last_event(self.input_redact)
                self.assertEqual(event.disposition, "redacted")

    def test_unchanged_request_is_sent_as_it_is(self):
        """A request that no guardrail changes is sent byte for byte."""
        self.link(self.input_redact)
        body = {"model": "gpt-6-luna", "messages": [user_message("Hi")]}
        raw = json.dumps(body, indent=2).encode()
        url = reverse(f"{Names.namespace}:{Names.passthrough}", kwargs={"name": PROXY_NAME, "path": "chat/completions"})
        response = self.client.post(url, data=raw, content_type="application/json", HTTP_X_API_KEY=self.key)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(self.fake.last_request.content, raw)

    def test_other_paths_are_not_screened(self):
        """Paths that carry no conversation, e.g. embeddings, are relayed unscreened."""
        self.link(self.input_block)
        url = reverse(f"{Names.namespace}:{Names.passthrough}", kwargs={"name": PROXY_NAME, "path": "embeddings"})
        body = json.dumps({"model": "text-embedding-3", "input": "forbidden"})
        response = self.client.post(url, data=body, content_type="application/json", HTTP_X_API_KEY=self.key)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(len(self.fake.requests), 1)

    def test_monitor_mode(self):
        """A guardrail in monitor mode records what it would have done, and lets the request through."""
        monitor = self.guardrail("test_proxy_input_monitor", mode="monitor")
        self.link(monitor)
        response = self.post("openai_chat")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertEqual(self.last_event(monitor).disposition, "monitored")

    def test_judge_tokens_are_charged(self):
        """The tokens of a guardrail's LLM judge are journaled and charged on their own, to the Guardrail and the Proxy."""
        judge = self.guardrail(
            "test_proxy_input_judge", strategy="llm_judge", config={"judgePrompt": "{text}"}, action="flag"
        )
        self.link(judge)
        with fake_client(MeteredJudgeClient()):
            response = self.post("openai_chat")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        # the request's own tokens, priced by the Proxy's Provider.
        self.record_charges.assert_called_once()
        self.assertEqual(self.record_charges.call_args.args[2].total_tokens, 15)
        charged = []
        for call in self.charge_guardrail_usage.call_args_list:
            meter, user_profile, source_locator, smarter_api_key = call.args
            self.assertEqual(user_profile, self.staff_user_profile)
            self.assertEqual(source_locator, self.test_proxy.record_locator)
            self.assertEqual(smarter_api_key.key_id, self.key_id())
            charged.extend(meter)
        self.assertEqual(len(charged), 1)
        judge_usage = charged[0]
        self.assertEqual(judge_usage.provider, JUDGE_PROVIDER)
        self.assertEqual((judge_usage.prompt_tokens, judge_usage.completion_tokens), (50, 5))
        self.assertEqual(judge_usage.guardrail_locator, judge.record_locator)
        self.assertEqual(self.last_event(judge).disposition, "flagged")

    ###########################################################################
    # Answers
    ###########################################################################
    def test_output_block(self):
        """A blocked answer is replaced by an error in the family's own format, and its tokens are still charged."""
        self.link(self.output_block)
        for name, family in self.families.items():
            with self.subTest(family=name):
                self.record_charges.reset_mock()
                self.fake.queue(json_response(family["response"]))
                response = self.post(name)
                self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST, response.content)
                self.assertEqual(response["Content-Type"], "application/json")
                self.assertEqual(json.loads(response.content), vendor_error(ApiFamily(name), OUTPUT_MESSAGE))
                self.record_charges.assert_called_once()
                event = self.last_event(self.output_block)
                self.assertEqual((event.proxy, event.stage, event.disposition), (self.test_proxy, "output", "blocked"))

    def test_output_redact(self):
        self.link(self.output_redact)
        for name, family in self.families.items():
            with self.subTest(family=name):
                self.fake.queue(json_response(family["response"]))
                response = self.post(name)
                self.assertEqual(response.status_code, HTTPStatus.OK, response.content)
                answer = json.loads(response.content)
                self.assertEqual(read_segment(answer, family["response_paths"][0]), REDACTED_ANSWER)
                self.assertNotIn(b"secret-1234", response.content)

    def test_gemini_json_array_stream(self):
        """A Gemini stream without alt=sse is a JSON array of responses, which is screened as a whole."""
        self.link(self.output_redact)
        chunk = self.families["gemini"]["response"]
        self.fake.queue(json_response([chunk, chunk]))
        response = self.post("gemini", stream=True)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        chunks = json.loads(response.content)
        self.assertEqual(len(chunks), 2)
        for answer in chunks:
            self.assertEqual(read_segment(answer, "candidates[0].content.parts[0].text"), REDACTED_ANSWER)

    def test_stream_redact(self):
        """A streamed answer is read whole, and redacted even where the secret is split across its pieces."""
        self.link(self.output_redact)
        for name, family in self.families.items():
            with self.subTest(family=name):
                self.record_charges.reset_mock()
                self.fake.queue(sse_response(get_test_text(family["stream_file"])))
                response = self.post(name, stream=True)
                self.assertEqual(response.status_code, HTTPStatus.OK)
                self.assertNotIsInstance(response, StreamingHttpResponse)
                self.assertTrue(response["Content-Type"].startswith("text/event-stream"))
                self.assertNotIn(b"secret-1234", response.content)
                slots = stream_slots(ApiFamily(name), parse_sse(response.content))
                self.assertEqual([slot.text for slot in slots.values()], [REDACTED_ANSWER])
                self.record_charges.assert_called_once()

    def test_stream_block(self):
        self.link(self.output_block)
        for name, family in self.families.items():
            with self.subTest(family=name):
                self.fake.queue(sse_response(get_test_text(family["stream_file"])))
                response = self.post(name, stream=True)
                self.assertEqual(response.status_code, HTTPStatus.BAD_REQUEST)
                self.assertEqual(response["Content-Type"], "application/json")
                self.assertEqual(json.loads(response.content), vendor_error(ApiFamily(name), OUTPUT_MESSAGE))

    def test_stream_without_output_guardrails(self):
        """A Proxy with only input guardrails still streams the answer as it arrives."""
        self.link(self.input_redact)
        stream = get_test_text(self.families["anthropic_messages"]["stream_file"])
        self.fake.queue(sse_response(stream))
        response = self.post("anthropic_messages", stream=True)
        self.assertIsInstance(response, StreamingHttpResponse)
        self.assertEqual(self.content(response), stream)

    def test_unchanged_answer_is_returned_as_it_is(self):
        """An answer that no guardrail changes is returned byte for byte, streamed or not."""
        self.link(self.output_redact)
        stream = get_test_text("anthropic-stream.txt")
        self.fake.queue(sse_response(stream))
        self.assertEqual(self.post("anthropic_messages", stream=True).content, stream)
        self.fake.queue(json_response({"choices": [{"message": {"content": "Hi"}}]}))
        self.assertEqual(json.loads(self.post("openai_chat").content), {"choices": [{"message": {"content": "Hi"}}]})

    def test_provider_errors_are_not_screened(self):
        """A provider's error carries no answer, and is returned as it is."""
        self.link(self.output_block)
        error = {"error": {"message": "forbidden model", "type": "invalid_request_error"}}
        self.fake.queue(json_response(error, status=HTTPStatus.NOT_FOUND))
        response = self.post("openai_chat")
        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        self.assertEqual(json.loads(response.content), error)
