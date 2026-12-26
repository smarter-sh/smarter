"""Tests for smarter.apps.backoffice.prompt.progress: a prompt's progress, as Server-Sent Events."""

import asyncio
import threading
import time
from collections.abc import AsyncGenerator
from http import HTTPStatus
from unittest import TestCase
from unittest.mock import MagicMock, patch

from django.http import HttpResponse, JsonResponse
from django.test import RequestFactory

from smarter.apps.backoffice.harness.signals import (
    chat_plugin_called,
    chat_request,
    llm_tool_requested,
    llm_tool_responded,
)
from smarter.apps.backoffice.mcpclient.signals import (
    mcpclient_tool_called,
    mcpclient_tool_failed,
    mcpclient_tool_responded,
)
from smarter.apps.backoffice.prompt.progress import events as progress_events
from smarter.apps.backoffice.prompt.progress import executor as progress_executor
from smarter.apps.backoffice.prompt.progress import receivers as progress_receivers
from smarter.apps.backoffice.prompt.progress import stream as progress_stream
from smarter.lib import json
from smarter.lib.logging.redis_log_handler import request_id_context, user_id_context
from smarter.lib.typing import SmarterDictType

TOOL_CALL = {"id": "call_1", "type": "function", "function": {"name": "get_current_weather", "arguments": '{"a": 1}'}}


def process_tool_call():
    """A stand-in for the provider's tool call loop, which sends the tool signals."""


def get_current_weather():
    """A stand-in for a built-in function, which sends the tool signals too."""


def collect(stream) -> list[str]:
    """The frames of an async SSE stream."""

    async def run():
        return [frame.decode() if isinstance(frame, bytes) else frame async for frame in stream]

    return asyncio.run(run())


def events(frames: list[str], name: str) -> list[SmarterDictType]:
    """The data of the frames of the named event."""
    prefix = f"event: {name}\ndata: "
    return [json.loads(frame[len(prefix) :]) for frame in frames if frame.startswith(prefix)]


class TestEmit(TestCase):
    """Test emit() and progress_sink()."""

    def test_emit_without_a_sink_does_nothing(self):
        progress_events.emit(progress_events.PromptProgressEvents.LLM_REQUEST, "nobody is listening")

    def test_emit_sends_to_the_current_sink_only(self):
        received: list[SmarterDictType] = []
        with progress_events.progress_sink(received.append):
            progress_events.emit(progress_events.PromptProgressEvents.LLM_REQUEST, "hello", iteration=1)
        progress_events.emit(progress_events.PromptProgressEvents.LLM_REQUEST, "after")
        self.assertEqual(received, [{"type": "llm_request", "message": "hello", "iteration": 1}])

    def test_a_failing_sink_never_fails_the_prompt(self):
        def sink(event):
            raise ValueError("broken sink")

        with progress_events.progress_sink(sink), patch.object(progress_events, "logger") as logger:
            progress_events.emit(progress_events.PromptProgressEvents.LLM_REQUEST, "hello")
        logger.exception.assert_called_once()

    def test_wants_event_stream(self):
        factory = RequestFactory()
        self.assertTrue(
            progress_stream.wants_event_stream(factory.post("/", HTTP_ACCEPT="text/event-stream, application/json"))
        )
        self.assertFalse(progress_stream.wants_event_stream(factory.post("/", HTTP_ACCEPT="application/json")))
        self.assertFalse(progress_stream.wants_event_stream(factory.post("/")))


class TestReceivers(TestCase):
    """Test that the prompt's signals become progress events."""

    def received(self, send) -> list[SmarterDictType]:
        received: list[SmarterDictType] = []
        with progress_events.progress_sink(received.append):
            send()
        return received

    def test_receivers_are_connected(self):
        for signal, uid in (
            (chat_request, "smarter.apps.backoffice.prompt.progress.chat_request"),
            (chat_plugin_called, "smarter.apps.backoffice.prompt.progress.chat_plugin_called"),
        ):
            with self.subTest(uid=uid):
                self.assertIn(uid, [receiver[0][0] for receiver in signal.receivers])

    def test_chat_request(self):
        # called directly: the prompt app's other receivers of these signals need a real prompt.
        first = self.received(lambda: progress_receivers.handle_chat_request(sender=None, iteration=1))
        second = self.received(lambda: progress_receivers.handle_chat_request(sender=None, iteration=2))
        self.assertEqual(first, [{"type": "llm_request", "message": "Sending the prompt to the LLM", "iteration": 1}])
        self.assertEqual(second[0]["message"], "Sending the tool results to the LLM")

    def test_tool_calls_from_the_tool_call_loop(self):
        requested = self.received(lambda: llm_tool_requested.send(sender=process_tool_call, tool_call=TOOL_CALL))
        responded = self.received(
            lambda: llm_tool_responded.send(sender=process_tool_call, tool_call=TOOL_CALL, tool_response="It is sunny.")
        )
        self.assertEqual(
            requested,
            [
                {
                    "type": "tool_requested",
                    "message": "Calling tool get_current_weather",
                    "tool": "get_current_weather",
                    "function": "get_current_weather",
                    "arguments": '{"a": 1}',
                }
            ],
        )
        self.assertEqual(responded[0]["message"], "Tool get_current_weather responded")
        self.assertEqual(responded[0]["result"], "It is sunny.")

    def test_tool_calls_are_described_by_their_tool_name(self):
        """A plugin's symbolic function name is replaced by the tool name that the provider sends."""
        tool_call = {"function": {"name": "smarter_plugin_0000000016", "arguments": "{}"}}
        received = self.received(
            lambda: (
                llm_tool_requested.send(sender=process_tool_call, tool_call=tool_call, tool_name="stackademy_sql"),
                llm_tool_responded.send(
                    sender=process_tool_call, tool_call=tool_call, tool_response={}, tool_name="stackademy_sql"
                ),
            )
        )
        self.assertEqual(received[0]["message"], "Calling tool stackademy_sql")
        self.assertEqual(received[0]["tool"], "stackademy_sql")
        self.assertEqual(received[0]["function"], "smarter_plugin_0000000016")
        self.assertEqual(received[1]["message"], "Tool stackademy_sql responded")
        self.assertEqual(received[1]["function"], "smarter_plugin_0000000016")

    def test_tool_signals_of_built_in_functions_are_not_duplicated(self):
        received = self.received(
            lambda: (
                llm_tool_requested.send(sender=get_current_weather, tool_call=TOOL_CALL),
                llm_tool_responded.send(sender=get_current_weather, tool_call=TOOL_CALL, tool_response={}),
            )
        )
        self.assertEqual(received, [])

    def test_long_tool_arguments_are_truncated(self):
        tool_call = {"function": {"name": "f", "arguments": {"text": "x" * 1000}}}
        received = self.received(lambda: llm_tool_requested.send(sender=process_tool_call, tool_call=tool_call))
        self.assertEqual(len(received[0]["arguments"]), progress_receivers.MAX_ARGUMENTS_LENGTH + 3)

    def test_long_tool_results_are_truncated(self):
        received = self.received(
            lambda: llm_tool_responded.send(sender=process_tool_call, tool_call=TOOL_CALL, tool_response="x" * 5000)
        )
        self.assertEqual(len(received[0]["result"]), progress_receivers.MAX_RESULT_LENGTH + 3)

    def test_a_malformed_tool_call_has_no_name(self):
        received = self.received(lambda: llm_tool_requested.send(sender=process_tool_call, tool_call=None))
        self.assertEqual(received[0]["tool"], "")

    def test_plugin_called(self):
        plugin = MagicMock()
        plugin.name = "stackademy_sql"
        received = self.received(lambda: progress_receivers.handle_chat_plugin_called(sender=None, plugin=plugin))
        self.assertEqual(
            received[0],
            {"type": "plugin_called", "message": "Running plugin stackademy_sql", "plugin": "stackademy_sql"},
        )

    def test_mcp_server_tool_calls(self):
        mcpclient = MagicMock()
        mcpclient.name = "github"
        received = self.received(
            lambda: (
                mcpclient_tool_called.send(
                    sender=None, mcpclient=mcpclient, tool_name="search_code", arguments={"q": "smarter"}
                ),
                mcpclient_tool_responded.send(
                    sender=None, mcpclient=mcpclient, tool_name="search_code", is_error=False, characters=10
                ),
                mcpclient_tool_failed.send(sender=None, mcpclient=mcpclient, tool_name="search_code", error="down"),
            )
        )
        self.assertEqual(
            [event["type"] for event in received],
            ["mcp_tool_called", "mcp_tool_responded", "mcp_tool_failed"],
        )
        self.assertEqual(received[0]["message"], "Calling MCP server github: search_code")
        self.assertEqual(received[0]["arguments"], '{"q": "smarter"}')
        self.assertFalse(received[1]["is_error"])
        self.assertEqual(received[2]["error"], "down")


class TestPromptEventStream(TestCase):
    """Test the prompt api's streaming response."""

    @staticmethod
    def on_error(e: Exception) -> HttpResponse:
        return JsonResponse({"error": str(e)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)

    def test_streams_the_progress_then_the_result(self):
        def complete():
            progress_events.emit(progress_events.PromptProgressEvents.LLM_REQUEST, "Sending the prompt to the LLM")
            llm_tool_requested.send(sender=process_tool_call, tool_call=TOOL_CALL)
            return JsonResponse({"data": "done"}, status=HTTPStatus.CREATED)

        frames = collect(progress_stream.prompt_event_stream(complete, self.on_error))
        self.assertEqual(frames[0], "retry: 3000\n\n")
        self.assertEqual([event["type"] for event in events(frames, "progress")], ["llm_request", "tool_requested"])
        self.assertEqual(events(frames, "result"), [{"status": 201, "response": {"data": "done"}}])
        self.assertTrue(frames[-1].startswith("event: result"))

    def test_a_failed_prompt_is_its_error_response(self):
        def complete():
            raise RuntimeError("the LLM is down")

        frames = collect(progress_stream.prompt_event_stream(complete, self.on_error))
        self.assertEqual(events(frames, "result"), [{"status": 500, "response": {"error": "the LLM is down"}}])

    def test_a_response_that_is_not_json_is_its_text(self):
        frames = collect(progress_stream.prompt_event_stream(lambda: HttpResponse("plain"), self.on_error))
        self.assertEqual(events(frames, "result"), [{"status": 200, "response": {"error": "plain"}}])

    def test_keeps_an_idle_connection_alive(self):
        def complete():
            time.sleep(0.2)
            return JsonResponse({})

        with patch.object(progress_stream, "KEEPALIVE_SECONDS", 0.05):
            frames = collect(progress_stream.prompt_event_stream(complete, self.on_error))
        self.assertIn(": keepalive\n\n", frames)

    def test_a_client_that_disconnects_does_not_stop_the_prompt(self):
        finished = []

        def complete():
            time.sleep(0.2)
            finished.append(True)
            return JsonResponse({})

        async def disconnect():
            stream = progress_stream.prompt_event_stream(complete, self.on_error)
            assert isinstance(stream, AsyncGenerator)
            await stream.__anext__()  # retry
            await stream.__anext__()  # keepalive, while the prompt runs
            await stream.aclose()
            await asyncio.sleep(0.5)

        with (
            patch.object(progress_stream, "logger") as logger,
            patch.object(progress_stream, "KEEPALIVE_SECONDS", 0.05),
        ):
            asyncio.run(disconnect())
        self.assertEqual(finished, [True])
        logger.info.assert_called_once()

    def test_the_response_is_an_uncached_event_stream(self):
        response = progress_stream.prompt_event_stream_response(lambda: JsonResponse({}), self.on_error)
        self.assertEqual(response["Content-Type"], "text/event-stream")
        self.assertEqual(response["Cache-Control"], "no-cache")
        self.assertEqual(response["X-Accel-Buffering"], "no")
        self.assertEqual(
            collect(response.streaming_content)[-1], 'event: result\ndata: {"status": 200, "response": {}}\n\n'
        )

    def test_the_prompt_runs_in_the_request_log_context(self):
        """The prompt runs after the middleware resets the request's log context, but logs in it."""
        contexts = []

        def complete():
            contexts.append((user_id_context.get(), request_id_context.get()))
            raise RuntimeError("the LLM is down")

        def on_error(e: Exception) -> HttpResponse:
            contexts.append((user_id_context.get(), request_id_context.get()))
            return self.on_error(e)

        user_token = user_id_context.set("User.a")
        request_token = request_id_context.set("abc123")
        try:
            response = progress_stream.prompt_event_stream_response(complete, on_error)
        finally:
            request_id_context.reset(request_token)
            user_id_context.reset(user_token)
        with patch.object(progress_stream, "logger"):
            collect(response.streaming_content)
        self.assertEqual(contexts, [("User.a", "abc123"), ("User.a", "abc123")])

    def test_the_prompt_runs_in_the_prompt_thread_pool(self):
        """The prompt runs in a thread of the prompts' own pool, not the event loop's default executor."""
        threads = []

        def complete():
            threads.append(threading.current_thread().name)
            return JsonResponse({})

        collect(progress_stream.prompt_event_stream(complete, self.on_error))
        self.assertEqual(len(threads), 1)
        self.assertTrue(threads[0].startswith(progress_executor.PROMPT_THREAD_NAME_PREFIX), threads[0])


class TestPromptExecutor(TestCase):
    """Test the prompts' thread pool."""

    def test_is_created_once_with_the_configured_size(self):
        """The pool is created on first use, with smarter_settings.prompt_threads threads, and reused."""
        with (
            patch.object(progress_executor, "_prompt_executor", None),
            patch.object(progress_executor, "smarter_settings", MagicMock(prompt_threads=3)),
        ):
            executor = progress_executor.prompt_executor()
            self.addCleanup(executor.shutdown)
            self.assertEqual(executor._max_workers, 3)  # pylint: disable=protected-access
            self.assertIs(progress_executor.prompt_executor(), executor)

    def test_its_threads_are_named(self):
        """Its threads are named smarter-prompt-<n>, so that they are recognizable in a thread dump."""
        name = progress_executor.prompt_executor().submit(lambda: threading.current_thread().name).result()
        self.assertTrue(name.startswith(progress_executor.PROMPT_THREAD_NAME_PREFIX), name)
