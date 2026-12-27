"""Test the Smarter Journal's Django admin."""

from unittest.mock import MagicMock

from django.test import RequestFactory
from openai.types.chat import (
    ChatCompletion,
    ChatCompletionContentPartImageParam,
)
from openai.types.chat.chat_completion_content_part_image_param import ImageURL
from pydantic import JsonValue

from smarter.apps.backoffice.prompt.contract.builders import prompt_result_v2
from smarter.apps.core.journal.admin import SAMJournalAdmin, prompt_text, response_text
from smarter.apps.core.journal.enum import SmarterJournalApiResponseKeys
from smarter.apps.core.journal.models import DOCUMENT_FIELDS, SAMJournal
from smarter.lib import json
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import (
    assistant_message,
    messages_json,
    system_message,
    text_part,
    user_message,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestSAMJournalAdmin(SmarterTestBase):
    """
    Test how the admin extracts a readable prompt and response from a journal entry's documents.

    The admin shows the last user message and the first choice's reply of a chat completion, for each version of the
    chat contract, and nothing for any other entry. The list doesn't load the documents, which can be large. The tests
    use unsaved entries; :meth:`lambda_result` builds the result of an LLMClient's handler.
    """

    request: JsonValue = {
        "path": "/api/v1/proxy/openai/chat/completions",
        "body": {
            "model": "gpt-4o-mini",
            "messages": messages_json(
                [
                    system_message("You are helpful."),
                    user_message("What's the weather?"),
                    assistant_message("Where?"),
                    user_message(
                        [
                            text_part("In San Francisco?"),
                            ChatCompletionContentPartImageParam(
                                type="image_url", image_url=ImageURL(url="https://example.com/sf.png")
                            ),
                        ],
                    ),
                ]
            ),
        },
    }
    response: JsonValue = {
        "id": "chatcmpl-example",
        "object": "chat.completion",
        "created": 1794809744,
        "model": "gpt-4o-mini-2024-07-18",
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": messages_json([assistant_message("It's 63F right now.")])[0],
            }
        ],
        "api": "smarter.sh/v1",
        "metadata": {"command": "prompt", "thing": "Prompt"},
    }

    def test_prompt_is_the_last_user_message(self):
        self.assertEqual(prompt_text(self.request), "In San Francisco?")

    def test_prompt_as_a_string(self):
        request: JsonValue = {"body": {"messages": messages_json([user_message("What's the weather?")])}}
        self.assertEqual(prompt_text(request), "What's the weather?")

    def test_response_is_the_first_choice(self):
        self.assertEqual(response_text(self.response), "It's 63F right now.")

    def lambda_result(self, body: JsonValue) -> dict[str, JsonValue]:
        """A prompt handler's Lambda style result, as an LLMClient's handler returns it."""
        assert isinstance(self.response, dict)
        completion = {key: value for key, value in self.response.items() if key not in ("api", "metadata")}
        completion["smarter"] = {"messages": messages_json([user_message("What's the weather?")]), "tools": []}
        return {"statusCode": 200, "body": body if body is not None else completion}

    def test_response_of_an_llmclient_prompt(self):
        """
        Test the reply of a prompt to an LLMClient, chat contract version 2, which the web console sends.

        The response document is built as the LLMClient's prompt view builds it, with prompt_result_v2(),
        not written by hand.
        """
        data, _, _ = prompt_result_v2(self.lambda_result(None))
        response: JsonValue = {
            SmarterJournalApiResponseKeys.DATA: data,
            "api": "smarter.sh/v1",
            "metadata": {"command": "prompt", "thing": "LLMClient"},
        }
        self.assertEqual(response_text(response), "It's 63F right now.")

    def test_response_of_an_llmclient_prompt_v1(self):
        """Test the reply of a prompt to an LLMClient, chat contract version 1, whose body may be JSON text."""
        completion = self.lambda_result(None)["body"]
        bodies: tuple[JsonValue, ...] = (
            completion,
            json.dumps(completion),
            {"error": {"status": 500}, "response": completion},
        )
        for body in bodies:
            response: JsonValue = {SmarterJournalApiResponseKeys.DATA: {"statusCode": 200, "body": body}}
            self.assertEqual(response_text(response), "It's 63F right now.", body)
        response = {SmarterJournalApiResponseKeys.DATA: {"statusCode": 200, "body": "not json"}}
        self.assertEqual(response_text(response), "")

    def test_response_of_a_bare_completion(self):
        """Test the reply of an entry that journals ChatCompletion.model_dump() itself."""
        completion = ChatCompletion.model_validate(self.response)
        self.assertEqual(response_text(completion.model_dump()), "It's 63F right now.")

    def test_response_without_choices(self):
        response = dict(self.response) if isinstance(self.response, dict) else {}
        response["choices"] = []
        self.assertEqual(response_text(response), "")

    def test_not_a_prompt(self):
        """An entry that isn't a chat completion, or that predates the journaling of bodies, shows nothing."""
        requests: tuple[JsonValue, ...] = (
            None,
            {},
            {"body": None},
            {"body": {"messages": "x"}},
            {"body": {"messages": messages_json([system_message("x")])}},
            {
                "body": {
                    "messages": [
                        {
                            OpenAIMessageKeys.MESSAGE_ROLE_KEY: OpenAIMessageKeys.USER_MESSAGE_KEY,
                            OpenAIMessageKeys.MESSAGE_CONTENT_KEY: [{"type": "unknown"}],
                        }
                    ]
                }
            },
        )
        for request in requests:
            self.assertEqual(prompt_text(request), "", request)
        responses: tuple[JsonValue, ...] = (None, {}, {"choices": ["x"]}, {"data": {"body": "x"}})
        for response in responses:
            self.assertEqual(response_text(response), "", response)

    def test_admin_fields(self):
        model_admin = SAMJournalAdmin(SAMJournal, MagicMock())
        entry = MagicMock(spec=SAMJournal)
        entry.request = self.request
        entry.response = self.response
        self.assertEqual(model_admin.prompt(entry), "In San Francisco?")
        self.assertEqual(model_admin.reply(entry), "It's 63F right now.")

    def test_list_defers_the_documents(self):
        """Test that the admin's queryset doesn't load the entries' documents."""
        model_admin = SAMJournalAdmin(SAMJournal, MagicMock())
        request = RequestFactory().get("/admin/journal/samjournal/")
        queryset = model_admin.get_queryset(request)
        deferred_fields, is_deferred = queryset.query.deferred_loading
        self.assertTrue(is_deferred)
        self.assertEqual(set(deferred_fields), set(DOCUMENT_FIELDS))

    def test_list_columns_are_fields(self):
        """Test that the list's thing and command are the model's choice fields, which the admin sorts by."""
        self.assertIn("thing", SAMJournalAdmin.list_display)
        self.assertIn("command", SAMJournalAdmin.list_display)
        self.assertIn("duration_ms", SAMJournalAdmin.list_display)
