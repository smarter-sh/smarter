"""Test the harness's part of actions: the action tools that it offers, and the guardrails on their text."""

from contextlib import nullcontext
from unittest.mock import MagicMock, patch

from smarter.apps.backoffice.guardrail.services import PipelineDisposition
from smarter.apps.backoffice.llmtool.actions import toolkit_loader as action_tools
from smarter.apps.backoffice.llmtool.actions.toolkit import SEND_EMAIL, ActionToolkit
from smarter.apps.backoffice.llmtool.toolkit_loaders import ACTIONS, toolkit_loader
from smarter.apps.backoffice.provider.services.text_completion.lib.harness import (
    SmarterHarness,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    tool_result_message,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.actions import (
    SAMLLMClientSpecConfigActions,
)
from smarter.lib.openai.messages import reply, system_message, user_message
from smarter.lib.unittest.base_classes import SmarterTestBase

EMAIL_SETTINGS = SAMLLMClientSpecConfigActions.model_validate({"email": {"to": ["help@example.com"]}})
"""An LLMClient that sends email."""


class TestHarnessActions(SmarterTestBase):
    """Test the action tools that the harness offers."""

    def setUp(self):
        super().setUp()
        self.client = SmarterHarness.__new__(SmarterHarness)
        # the provider that its api sends requests to.
        self.client._base_url = "https://api.example.com/v1/"
        self.client._api_key = None
        self.client._provider = None
        self.client._provider_name = None
        self.client._messages = [system_message("You are a test."), user_message("Please have someone call me.")]
        self.client.tools = None
        self.client.offered_toolkits = {}
        self.client.offered_functions = {}
        self.client.guardrail_pipeline = None
        self.client.model = "gpt-test"
        self.prompt = MagicMock(pk=11)
        self.prompt.llmclient.pk = 4
        self.prompt.llmclient.actions_settings.return_value = EMAIL_SETTINGS
        self.client._prompt = self.prompt

    def test_the_action_tools_are_offered(self):
        self.client.offer_toolkits([toolkit_loader(ACTIONS)])
        toolkit = self.client.toolkit_named(ACTIONS)
        assert isinstance(toolkit, ActionToolkit)
        self.assertEqual([tool["function"]["name"] for tool in self.client.tools or []], [SEND_EMAIL])
        self.assertEqual(set(self.client.offered_functions), {SEND_EMAIL})
        self.assertEqual((toolkit.llmclient_id, toolkit.prompt_id, toolkit.taken), (4, 11, 0))
        self.assertIs(self.client.tool_dispatcher().toolkit_for(SEND_EMAIL), toolkit)

    def test_earlier_actions_count(self):
        messages = self.client._messages
        assert messages is not None
        messages.append(tool_result_message('{"status": "queued"}', tool_call_id="call_1", name=SEND_EMAIL))
        self.client.offer_toolkits([toolkit_loader(ACTIONS)])
        toolkit = self.client.toolkit_named(ACTIONS)
        assert isinstance(toolkit, ActionToolkit)
        self.assertEqual(toolkit.taken, 1)

    def test_no_action_tools(self):
        """No prompt, no settings, no channel, or a model that can't call tools: no action tools."""
        self.client._prompt = None
        self.client.offer_toolkits([toolkit_loader(ACTIONS)])
        self.assertIsNone(self.client.toolkit_named(ACTIONS))
        self.client._prompt = self.prompt
        self.prompt.llmclient.actions_settings.return_value = None
        self.client.offer_toolkits([toolkit_loader(ACTIONS)])
        self.assertIsNone(self.client.toolkit_named(ACTIONS))
        self.prompt.llmclient.actions_settings.return_value = SAMLLMClientSpecConfigActions()
        self.client.offer_toolkits([toolkit_loader(ACTIONS)])
        self.assertIsNone(self.client.toolkit_named(ACTIONS))
        self.prompt.llmclient.actions_settings.return_value = EMAIL_SETTINGS
        with patch.object(action_tools, "TOOLS_UNSUPPORTED_MODELS", {"gpt-test"}):
            self.client.offer_toolkits([toolkit_loader(ACTIONS)])
        self.assertIsNone(self.client.toolkit_named(ACTIONS))
        self.assertIsNone(self.client.tools)


class TestActionGuardrails(SmarterTestBase):
    """Test the output guardrails that screen an action's text before it is queued."""

    def setUp(self):
        super().setUp()
        self.client = SmarterHarness.__new__(SmarterHarness)
        # the provider that its api sends requests to.
        self.client._base_url = "https://api.example.com/v1/"
        self.client._api_key = None
        self.client._provider = None
        self.client._provider_name = None
        self.client.guardrail_pipeline = None
        self.pipeline = MagicMock()
        self.pipeline.llmclient.record_locator = "llmclient-test"
        patcher = patch.object(SmarterHarness, "append_note")
        patcher.start()
        self.addCleanup(patcher.stop)
        charged = patch.object(SmarterHarness, "charged_guardrail_calls", return_value=nullcontext())
        self.charged = charged.start()
        self.addCleanup(charged.stop)

    def screen(self, result: MagicMock):
        """Screen an action's text with a pipeline that returns the result."""
        self.pipeline.run_post.return_value = result
        self.client.guardrail_pipeline = self.pipeline
        screened = self.client.handle_action_guardrails("Call 555-0100.")
        return screened

    def result(self, disposition: PipelineDisposition, blocked: bool = False, text: str = "") -> MagicMock:
        """A pipeline's result."""
        result = MagicMock(disposition=disposition, blocked=blocked, triggered_findings=[], outcomes=[])
        result.completion.return_value = reply([text])
        return result

    def test_without_guardrails(self):
        self.assertEqual(self.client.handle_action_guardrails("Hi."), "Hi.")
        self.pipeline.guardrails_for.return_value = []
        self.client.guardrail_pipeline = self.pipeline
        self.assertEqual(self.client.handle_action_guardrails("Hi."), "Hi.")
        self.pipeline.run_post.assert_not_called()

    def test_a_text_that_passes(self):
        self.assertEqual(self.screen(self.result(PipelineDisposition.ALLOWED)), "Call 555-0100.")
        sent = self.pipeline.run_post.call_args.args[0]
        self.assertEqual(sent.choices[0].message.content, "Call 555-0100.")
        self.charged.assert_called_with("llmclient-test")

    def test_a_redacted_text(self):
        self.assertEqual(
            self.screen(self.result(PipelineDisposition.REDACTED, text="Call [REDACTED].")), "Call [REDACTED]."
        )

    def test_a_blocked_text(self):
        self.assertIsNone(self.screen(self.result(PipelineDisposition.BLOCKED, blocked=True)))

    def test_a_transformed_text_without_content(self):
        result = self.result(PipelineDisposition.TRANSFORMED)
        completion = reply(["x"])
        completion.choices[0].message.content = None
        result.completion.return_value = completion
        self.assertEqual(self.screen(result), "Call 555-0100.")
