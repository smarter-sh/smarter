"""Test the action tools: what the LLM is offered, how its calls are checked, and what is queued."""

from typing import Optional
from unittest.mock import patch

from smarter.apps.backoffice.llmtool.actions.toolkit import (
    BLOCKED_TEXT,
    EMAIL_RESOURCE_NAME,
    LIMIT_TEXT,
    POST_TO_SLACK,
    SEND_EMAIL,
    SLACK_RESOURCE_NAME,
    ActionToolkit,
    ActionToolResult,
    actions_taken,
)
from smarter.apps.backoffice.llmtool.toolkit import ToolWait
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    tool_result_message,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.actions import (
    SAMLLMClientSpecConfigActions,
)
from smarter.common.conf import smarter_settings
from smarter.lib import json
from smarter.lib.openai.messages import user_message
from smarter.lib.unittest.base_classes import SmarterTestBase

QUEUE = "smarter.apps.backoffice.llmtool.tasks.queue.queue_send_action_email"
"""The queue function that the toolkit imports when it sends."""

SLACK_QUEUE = "smarter.apps.backoffice.llmtool.tasks.queue.queue_post_action_slack_message"
"""The queue function that the toolkit imports when it posts."""

SETTINGS = "smarter.apps.backoffice.llmtool.actions.toolkit.smarter_settings"
"""The platform's settings, as the toolkit reads them."""

SLACK_SETTINGS = SAMLLMClientSpecConfigActions.model_validate(
    {"email": {"to": ["help@example.com"]}, "slack": {"channel": "#Registrar"}}
)
"""An LLMClient that sends email and posts to the registrar's channel."""

EMAIL_SETTINGS = SAMLLMClientSpecConfigActions.model_validate(
    {"email": {"to": ["help@example.com"]}, "maxPerConversation": 2}
)
"""An LLMClient that sends email to one address, at most twice per conversation."""


def unchanged(text: str) -> Optional[str]:
    """A screen whose Guardrails let every text through."""
    return text


class TestActionToolkit(SmarterTestBase):
    """Test the toolkit of the action tools."""

    def toolkit(self, taken: int = 0, screen_text=unchanged) -> ActionToolkit:
        """A toolkit of an LLMClient that sends email."""
        toolkit = ActionToolkit(
            llmclient_id=4, prompt_id=11, settings=EMAIL_SETTINGS, taken=taken, screen_text=screen_text
        )
        return toolkit

    def test_the_email_tool_is_offered(self):
        toolkit = self.toolkit()
        self.assertEqual(toolkit.offered(), [SEND_EMAIL])
        names = [tool["function"]["name"] for tool in toolkit.tools]
        self.assertEqual(names, [SEND_EMAIL])
        parameters = toolkit.tools[0]["function"]["parameters"]
        self.assertEqual(set(parameters["properties"]), {"subject", "body"})
        self.assertTrue(toolkit.owns(SEND_EMAIL))
        self.assertFalse(toolkit.owns("get_weather"))

    def test_no_tools_without_a_channel(self):
        """A manifest with actions but no channel offers nothing."""
        toolkit = ActionToolkit(4, 11, SAMLLMClientSpecConfigActions(), 0, unchanged)
        self.assertEqual(toolkit.offered(), [])
        self.assertEqual(toolkit.tools, [])
        self.assertFalse(toolkit.owns(SEND_EMAIL))

    def test_the_protocol(self):
        """An action needs nobody's agreement of its own, is charged to nothing, and is never cached."""
        toolkit = self.toolkit()
        self.assertEqual(toolkit.display_name(SEND_EMAIL), SEND_EMAIL)
        self.assertEqual(toolkit.resource_name(SEND_EMAIL), EMAIL_RESOURCE_NAME)
        self.assertIsNone(toolkit.resource_name("get_weather"))
        self.assertEqual(toolkit.waits_for(SEND_EMAIL), ToolWait.NONE)
        self.assertIsNone(toolkit.budget_resource(SEND_EMAIL))
        with patch(QUEUE):
            answer = toolkit.answer(SEND_EMAIL, {"subject": "Hi", "body": "Please call."})
        self.assertEqual(answer.output, {"status": "queued", "message": ""})
        self.assertFalse(toolkit.cacheable(SEND_EMAIL, answer))

    def test_an_email_is_queued(self):
        """The subject is one line, so that the LLM can't add a header, and the count goes up."""
        toolkit = self.toolkit()
        with patch(QUEUE) as queue:
            result = toolkit.call(SEND_EMAIL, json.dumps({"subject": "A seat\nBcc: x@example.com", "body": "Hi."}))
        self.assertEqual(result, {"status": "queued", "message": ""})
        queue.assert_called_once_with(4, 11, "A seat Bcc: x@example.com", "Hi.")
        self.assertEqual(toolkit.taken, 1)

    def test_invalid_arguments(self):
        toolkit = self.toolkit()
        with patch(QUEUE) as queue:
            missing = toolkit.call(SEND_EMAIL, {"subject": "Hi"})
            extra = toolkit.call(SEND_EMAIL, {"subject": "Hi", "body": "x", "to": "x@example.com"})
            not_json = toolkit.call(SEND_EMAIL, "{not json")
            unknown = toolkit.call("smarter_action_post_to_slack", {})
        for result in (missing, extra, not_json, unknown):
            with self.subTest(result=result):
                self.assertEqual(ActionToolResult.model_validate(result).status, "invalid")
        self.assertIn("body", ActionToolResult.model_validate(missing).message)
        self.assertIn("to", ActionToolResult.model_validate(extra).message)
        queue.assert_not_called()

    def test_the_limit(self):
        """Past maxPerConversation, nothing is queued, and the LLM is told why."""
        toolkit = self.toolkit(taken=2)
        with patch(QUEUE) as queue:
            result = toolkit.call(SEND_EMAIL, {"subject": "Hi", "body": "Please call."})
        self.assertEqual(result, {"status": "refused", "message": LIMIT_TEXT})
        queue.assert_not_called()

    def test_guardrails_screen_the_text(self):
        """A redacted text is sent redacted; a blocked subject or body sends nothing."""
        toolkit = self.toolkit(screen_text=lambda text: text.replace("555-0100", "[REDACTED]"))
        with patch(QUEUE) as queue:
            toolkit.call(SEND_EMAIL, {"subject": "Call me", "body": "My number is 555-0100."})
        queue.assert_called_once_with(4, 11, "Call me", "My number is [REDACTED].")
        blocked = self.toolkit(screen_text=lambda text: None if "secret" in text else text)
        with patch(QUEUE) as queue:
            result = blocked.call(SEND_EMAIL, {"subject": "Hi", "body": "The secret is 42."})
        self.assertEqual(result, {"status": "refused", "message": BLOCKED_TEXT})
        queue.assert_not_called()
        self.assertEqual(blocked.taken, 0)


class TestSlackAction(SmarterTestBase):
    """Test the Slack tool, which posts only to a channel that the platform's operator allows."""

    def setUp(self):
        super().setUp()
        allowed = smarter_settings.model_copy(update={"subsystem_slack_action_channels": ["registrar"]})
        self.enterContext(patch(SETTINGS, allowed))
        self.toolkit = ActionToolkit(4, 11, SLACK_SETTINGS, 0, unchanged)

    def test_the_slack_tool_is_offered(self):
        self.assertEqual(self.toolkit.offered(), [SEND_EMAIL, POST_TO_SLACK])
        names = [tool["function"]["name"] for tool in self.toolkit.tools]
        self.assertEqual(names, [SEND_EMAIL, POST_TO_SLACK])
        self.assertEqual(self.toolkit.resource_name(POST_TO_SLACK), SLACK_RESOURCE_NAME)

    def test_a_channel_that_is_no_longer_allowed(self):
        """A channel that the operator removed from the list is no longer offered."""
        no_channels = smarter_settings.model_copy(update={"subsystem_slack_action_channels": []})
        with patch(SETTINGS, no_channels):
            self.assertEqual(self.toolkit.offered(), [SEND_EMAIL])
            with patch(SLACK_QUEUE) as queue:
                result = self.toolkit.call(POST_TO_SLACK, {"text": "Hi."})
        self.assertEqual(ActionToolResult.model_validate(result).status, "invalid")
        queue.assert_not_called()

    def test_a_message_is_queued(self):
        with patch(SLACK_QUEUE) as queue:
            result = self.toolkit.call(POST_TO_SLACK, {"text": "Sam asks for a callback about Python 101."})
        self.assertEqual(result, {"status": "queued", "message": ""})
        queue.assert_called_once_with(4, 11, "Sam asks for a callback about Python 101.")
        self.assertEqual(self.toolkit.taken, 1)

    def test_a_blocked_message(self):
        toolkit = ActionToolkit(4, 11, SLACK_SETTINGS, 0, lambda text: None)
        with patch(SLACK_QUEUE) as queue:
            result = toolkit.call(POST_TO_SLACK, {"text": "The secret is 42."})
        self.assertEqual(result, {"status": "refused", "message": BLOCKED_TEXT})
        queue.assert_not_called()

    def test_invalid_text(self):
        with patch(SLACK_QUEUE) as queue:
            empty = self.toolkit.call(POST_TO_SLACK, {"text": ""})
            extra = self.toolkit.call(POST_TO_SLACK, {"text": "Hi.", "channel": "general"})
        self.assertEqual(ActionToolResult.model_validate(empty).status, "invalid")
        self.assertIn("channel", ActionToolResult.model_validate(extra).message)
        queue.assert_not_called()


class TestActionsTaken(SmarterTestBase):
    """Test counting a conversation's actions from its thread."""

    def test_only_queued_actions_count(self):
        thread: list[SmarterThreadMessage] = [
            user_message("Please ask someone to call me."),
            tool_result_message('{"status": "queued", "message": ""}', tool_call_id="call_1", name=SEND_EMAIL),
            tool_result_message('{"status": "refused", "message": "x"}', tool_call_id="call_2", name=SEND_EMAIL),
            tool_result_message("not json", tool_call_id="call_3", name=SEND_EMAIL),
            tool_result_message('["queued"]', tool_call_id="call_4", name=SEND_EMAIL),
            tool_result_message('{"status": "queued"}', tool_call_id="call_5", name="get_weather"),
            tool_result_message('{"status": "queued"}', tool_call_id="call_6", name=SEND_EMAIL),
            tool_result_message('{"status": "queued"}', tool_call_id="call_7", name=POST_TO_SLACK),
        ]
        self.assertEqual(actions_taken(thread), 3)
        self.assertEqual(actions_taken([]), 0)
