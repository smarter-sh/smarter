"""
Test the harness's part of agents: the agent tools that it offers, and a prompt asked by another, which never waits.

and skips its LLMClient's Interview.
"""

from unittest.mock import MagicMock, patch

from openai.types.chat.chat_completion_message_tool_call import (
    ChatCompletionMessageToolCall,
    Function,
)

from smarter.apps.backoffice.harness.base.confirmations import (
    ASKED_BY_AGENT_TEXT,
)
from smarter.apps.backoffice.harness.harness import (
    SmarterHarness,
)
from smarter.apps.backoffice.llmtool.agents import toolkit_loader as agent_tools
from smarter.apps.backoffice.llmtool.agents.chain import agent_chain_context
from smarter.apps.backoffice.llmtool.agents.toolkit import (
    AgentToolkit,
    function_name_for,
)
from smarter.apps.backoffice.llmtool.toolkit import ToolWait
from smarter.apps.backoffice.llmtool.toolkit_loaders import AGENTS, toolkit_loader
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    tool_result_message,
)
from smarter.apps.frontoffice.interview.runner import InterviewRunner
from smarter.lib.openai.messages import system_message, user_message
from smarter.lib.unittest.base_classes import SmarterTestBase

LINKS = "smarter.apps.frontoffice.llmclient.models.LLMClientAgent.links_of"
"""The LLMClient's links to its agents, which the harness reads."""


def fake_link(agent_id: int, name: str) -> MagicMock:
    """A link to an agent, with the fields that the toolkit reads."""
    link = MagicMock(agent_id=agent_id, description="")
    link.agent.name = name
    link.agent.description = f"The {name}."
    return link


class TestHarnessAgents(SmarterTestBase):
    """Test the agent tools that the harness offers."""

    def setUp(self):
        super().setUp()
        self.client = SmarterHarness.__new__(SmarterHarness)
        # the provider that its api sends requests to.
        self.client._base_url = "https://api.example.com/v1/"
        self.client._api_key = None
        self.client._provider = None
        self.client._provider_name = None
        self.client._messages = [system_message("You are a test."), user_message("Are there seats in AI 101?")]
        self.client.tools = None
        self.client.offered_toolkits = {}
        self.client.offered_functions = {}
        self.client.model = "gpt-test"
        self.prompt = MagicMock(pk=11)
        self.prompt.llmclient.pk = 4
        self.prompt.llmclient.agents_max_per_conversation = 3
        self.client._prompt = self.prompt
        self.name = function_name_for("registrar")
        patcher = patch(LINKS, return_value=[fake_link(7, "registrar")])
        self.links = patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_agent_tools_are_offered(self):
        self.client.offer_toolkits([toolkit_loader(AGENTS)])
        toolkit = self.client.toolkit_named(AGENTS)
        assert isinstance(toolkit, AgentToolkit)
        self.assertEqual([tool["function"]["name"] for tool in self.client.tools or []], [self.name])
        self.assertEqual(set(self.client.offered_functions), {self.name})
        self.assertEqual((toolkit.max_per_conversation, toolkit.asked), (3, 0))
        self.assertIs(self.client.tool_dispatcher().toolkit_for(self.name), toolkit)

    def test_earlier_questions_count(self):
        messages = self.client._messages
        assert messages is not None
        messages.append(tool_result_message('{"status": "answered"}', tool_call_id="call_1", name=self.name))
        self.client.offer_toolkits([toolkit_loader(AGENTS)])
        toolkit = self.client.toolkit_named(AGENTS)
        assert isinstance(toolkit, AgentToolkit)
        self.assertEqual(toolkit.asked, 1)

    def test_no_agent_tools(self):
        """No prompt, no agents, no links, a model that can't call tools, or only agents in the chain: no tools."""
        self.client._prompt = None
        self.client.offer_toolkits([toolkit_loader(AGENTS)])
        self.assertIsNone(self.client.toolkit_named(AGENTS))
        self.client._prompt = self.prompt
        self.prompt.llmclient.agents_max_per_conversation = None
        self.client.offer_toolkits([toolkit_loader(AGENTS)])
        self.assertIsNone(self.client.toolkit_named(AGENTS))
        self.prompt.llmclient.agents_max_per_conversation = 3
        self.links.return_value = []
        self.client.offer_toolkits([toolkit_loader(AGENTS)])
        self.assertIsNone(self.client.toolkit_named(AGENTS))
        self.links.return_value = [fake_link(7, "registrar")]
        with patch.object(agent_tools, "TOOLS_UNSUPPORTED_MODELS", {"gpt-test"}):
            self.client.offer_toolkits([toolkit_loader(AGENTS)])
        self.assertIsNone(self.client.toolkit_named(AGENTS))
        with agent_chain_context(7), agent_chain_context(4):
            self.client.offer_toolkits([toolkit_loader(AGENTS)])
        self.assertIsNone(self.client.toolkit_named(AGENTS))
        self.assertIsNone(self.client.tools)


class TestAskedByAgentNeverWaits(SmarterTestBase):
    """Test that a prompt that another LLMClient's started declines the calls that would wait for a person."""

    decline_tool_call: MagicMock
    pause_for_confirmation: MagicMock
    pause_for_approval: MagicMock
    process_tool_call: MagicMock

    def setUp(self):
        super().setUp()
        self.client = SmarterHarness.__new__(SmarterHarness)
        self.tool_call = ChatCompletionMessageToolCall(
            id="call_1", type="function", function=Function(name="mcp_1_delete", arguments="{}")
        )
        for method, value in (
            ("is_question", False),
            ("ask_one_question", False),
            ("pause_for_confirmation", None),
            ("pause_for_approval", True),
            ("process_tool_call", None),
            ("decline_tool_call", None),
        ):
            patcher = patch.object(SmarterHarness, method, return_value=value)
            setattr(self, method, patcher.start())
            self.addCleanup(patcher.stop)
        screened = patch.object(SmarterHarness, "screen_tool_call", side_effect=lambda tool_call: tool_call)
        screened.start()
        self.addCleanup(screened.stop)

    def answer(self, waits_for: ToolWait) -> bool:
        """Answer the round's call, which waits for someone."""
        with patch.object(SmarterHarness, "tool_waits_for", return_value=waits_for):
            answered = self.client.answer_tool_calls([self.tool_call])
        return answered

    def test_a_call_that_waits_is_declined(self):
        for waits_for in (ToolWait.USER, ToolWait.APPROVER):
            with self.subTest(waits_for=waits_for):
                self.decline_tool_call.reset_mock()
                with agent_chain_context(1), agent_chain_context(2):
                    self.assertTrue(self.answer(waits_for))
                self.decline_tool_call.assert_called_once_with(
                    "call_1", "mcp_1_delete", "deny", text=ASKED_BY_AGENT_TEXT
                )
        self.pause_for_confirmation.assert_not_called()
        self.pause_for_approval.assert_not_called()
        self.process_tool_call.assert_not_called()

    def test_a_chat_still_waits(self):
        with agent_chain_context(1):
            self.assertFalse(self.answer(ToolWait.USER))
        self.pause_for_confirmation.assert_called_once()
        self.decline_tool_call.assert_not_called()

    def test_a_call_that_doesnt_wait_runs(self):
        with agent_chain_context(1), agent_chain_context(2):
            self.assertTrue(self.answer(ToolWait.NONE))
        self.process_tool_call.assert_called_once()


class TestAskedByAgentSkipsTheInterview(SmarterTestBase):
    """Test that a prompt that another LLMClient asked skips its LLMClient's Interview, which nobody could answer."""

    def setUp(self):
        super().setUp()
        self.client = SmarterHarness.__new__(SmarterHarness)
        self.interview = MagicMock(name="interview")
        prompt = MagicMock(spec=Prompt)
        prompt.llmclient.interview = self.interview
        self.client.prompt = prompt
        self.client.tools = None
        self.client.offered_toolkits = {}
        self.client.offered_functions = {}

    def test_a_chat_has_its_interview(self):
        with agent_chain_context(1):
            self.assertIs(InterviewRunner(self.client).interview_of_prompt(), self.interview)
            self.assertTrue(self.client.interview.is_held())

    def test_an_asked_prompt_has_none(self):
        with agent_chain_context(1):
            with agent_chain_context(2):
                self.assertFalse(self.client.interview.is_held())
                self.assertFalse(self.client.interview.waits())
