"""
Test the verify_stackademy management command, :mod:`smarter.apps.frontoffice.llmclient.management.commands.verify_stackademy`.

The chat api that the command prompts is patched, so no LLM is called. ``SmarterCommand.handle_completed_failure()``
calls ``sys.exit(1)`` when it is given an exception, so a failure is asserted as ``SystemExit``.
The Stackademy manifests are in their own repository, https://github.com/smarter-sh/stackademy, whose
pre-commit hooks validate each one against its kind's JSON Schema.
"""

import io
from contextlib import redirect_stdout
from http import HTTPStatus
from typing import cast
from unittest import mock

from django.core.management import CommandError, call_command

from smarter.apps.backoffice.prompt.contract.models import PromptChatApiMessage
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    note_message,
    tool_result_message,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.frontoffice.llmclient.management.commands import verify_stackademy
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import assistant_message

MODULE = "smarter.apps.frontoffice.llmclient.management.commands.verify_stackademy"
UNKNOWN_ACCOUNT_NUMBER = "9999-9999-9999"
UNKNOWN_LLMCLIENT_NAME = "test_verify_stackademy_no_such_llmclient"
TOOL_CALL = note_message("openai called this tool: a_plugin()")
ANSWER = assistant_message("Yes, we offer CS210, Artificial Intelligence.")


def plugin_result(content: str) -> SmarterThreadMessage:
    """Return the tool message of a_plugin's result, as the LLMClient's thread holds it."""
    message = tool_result_message(content, tool_call_id="call_1", name="a_plugin")
    return message


class TestVerifyStackademy(TestAccountMixin):
    """Test that verify_stackademy prompts each Stackademy LLMClient, and fails when one doesn't work."""

    def setUp(self):
        super().setUp()
        self.account_number = self.account.account_number
        self.username = self.admin_user.username

    def call(self, *args, **kwargs) -> str:
        """
        Call a manage.py command, and return what it printed.

        :returns: The command's stdout, and anything it printed.
        :rtype: str
        """
        output = io.StringIO()
        with redirect_stdout(output):
            call_command(*args, stdout=output, **kwargs)
        return output.getvalue()

    def test_verify_stackademy(self):
        """Test that verify_stackademy verifies the LLMClients of the account's admin."""
        with mock.patch(f"{MODULE}.Command.verify_llmclients") as verify_llmclients:
            self.call("verify_stackademy", account_number=self.account_number)
        verify_llmclients.assert_called_once_with(user_profile=self.user_profile)

    def test_verify_stackademy_failure(self):
        """Test that verify_stackademy fails when an LLMClient doesn't work."""
        with mock.patch(f"{MODULE}.Command.verify_llmclients", side_effect=CommandError("broken")):
            with self.assertRaises(SystemExit):
                self.call("verify_stackademy", account_number=self.account_number)

    def test_verify_stackademy_unknown_account(self):
        """Test that verify_stackademy verifies nothing for an account that does not exist."""
        with mock.patch(f"{MODULE}.Command.verify_llmclients") as verify_llmclients:
            with self.assertRaises(SystemExit):
                self.call("verify_stackademy", account_number=UNKNOWN_ACCOUNT_NUMBER)
        verify_llmclients.assert_not_called()

    def test_verify_llmclients(self):
        """Test that verify_llmclients verifies both LLMClients, and deletes its single-use api key."""
        command = verify_stackademy.Command()
        with mock.patch.object(command, "verify_llmclient", side_effect=[None, CommandError("broken")]) as verify:
            with self.assertRaises(CommandError):
                command.verify_llmclients(user_profile=self.user_profile)
        self.assertEqual(
            [call.kwargs["name"] for call in verify.call_args_list], list(verify_stackademy.STACKADEMY_LLMCLIENTS)
        )
        self.assertFalse(SmarterAuthToken.objects.filter(name="verify_stackademy").exists())

    def verify(self, *messages: SmarterThreadMessage, status: int = HTTPStatus.OK) -> str:
        """
        Verify an LLMClient whose chat api answers the prompt with ``messages``.

        :returns: What the command printed.
        """
        config = mock.Mock(status_code=HTTPStatus.OK)
        config.json.return_value = {"data": {"session_key": "a-session-key"}}
        prompt = mock.Mock(status_code=status, content=b"the response")
        prompt.json.return_value = {"api": "smarter.sh/v1", "data": {"status": status, "messages": list(messages)}}
        command = verify_stackademy.Command(stdout=io.StringIO())
        with (
            mock.patch.object(verify_stackademy.LLMClient.objects, "get", return_value=mock.Mock(id=1)),
            mock.patch.object(verify_stackademy.LLMClientAPIKey, "has_active_api_key", return_value=False),
            mock.patch("smarter.apps.frontoffice.llmclient.prompting.chat_api.APIClient") as api_client,
        ):
            api_client.return_value.post.side_effect = [config, prompt]
            command.verify_llmclient(name="stackademy_api", user_profile=self.user_profile, token_key="a-key")
        paths = [call.args[0] for call in api_client.return_value.post.call_args_list]
        self.assertEqual(paths, ["/api/v1/llm-clients/1/config/", "/api/v1/llm-clients/1/prompt/"])
        return command.stdout.getvalue()

    def test_verify_llmclient(self):
        """Test that an LLMClient works when its plugin returns data and the LLM answers."""
        tool = plugin_result('[{"course_code": "CS210"}]')
        output = self.verify(TOOL_CALL, tool, ANSWER)
        self.assertIn("LLMClient stackademy_api works", output)

    def test_verify_llmclient_failures(self):
        """Test that an LLMClient doesn't work without a tool call, its data, or an answer."""
        cases: list[tuple[list[SmarterThreadMessage], str]] = [([ANSWER], "did not call its plugin")]
        for content in ("", '""', "[]", " "):
            cases.append(([TOOL_CALL, plugin_result(content), ANSWER], "no data"))
        cases.append(([TOOL_CALL, plugin_result("not json")], "did not answer"))
        for messages, error in cases:
            with self.subTest(messages=messages):
                with self.assertRaisesRegex(CommandError, error):
                    self.verify(*messages)

    def test_verify_llmclient_prompt_failure(self):
        """Test that an LLMClient doesn't work when its prompt fails, or its response is invalid."""
        with self.assertRaisesRegex(CommandError, "failed with status 401"):
            self.verify(status=HTTPStatus.UNAUTHORIZED)
        with self.assertRaisesRegex(CommandError, "invalid prompt response"):
            # deliberately invalid: a message without a role.
            self.verify(cast(SmarterThreadMessage, {"content": "a message without a role"}))

    def test_an_llmclient_with_an_api_key_of_its_own_is_skipped(self):
        """An LLMClient that refuses the command's API key is skipped with a warning, which doesn't fail a deployment."""
        command = verify_stackademy.Command(stdout=io.StringIO())
        with (
            mock.patch.object(verify_stackademy.LLMClient.objects, "get", return_value=mock.Mock(id=1)),
            mock.patch.object(verify_stackademy.LLMClientAPIKey, "has_active_api_key", return_value=True),
            mock.patch.object(verify_stackademy, "prompt_llmclient") as prompt_llmclient,
        ):
            command.verify_llmclient(name="stackademy_api", user_profile=self.user_profile, token_key="a-key")
        prompt_llmclient.assert_not_called()
        self.assertIn("was not verified", command.stdout.getvalue())

    def test_verify_llmclient_does_not_exist(self):
        """Test that verify_llmclient fails for an LLMClient that does not exist."""
        command = verify_stackademy.Command()
        with self.assertRaisesRegex(CommandError, "does not exist"):
            command.verify_llmclient(name=UNKNOWN_LLMCLIENT_NAME, user_profile=self.user_profile, token_key="a-key")

    def test_is_empty_tool_result(self):
        """Test that a tool message whose content is a list of parts is empty only when it has none."""
        is_empty = verify_stackademy.Command.is_empty_tool_result
        self.assertTrue(is_empty(PromptChatApiMessage(role=OpenAIMessageKeys.TOOL_MESSAGE_KEY, content=None)))
        self.assertFalse(
            is_empty(
                PromptChatApiMessage(
                    role=OpenAIMessageKeys.TOOL_MESSAGE_KEY, content=[{"type": "text", "text": "data"}]
                )
            )
        )
