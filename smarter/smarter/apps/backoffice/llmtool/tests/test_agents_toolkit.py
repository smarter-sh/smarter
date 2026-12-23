"""Test the agent tools: which LLMClients the LLM is offered, how its questions are checked, asked and answered."""

from typing import Optional
from unittest.mock import patch

from smarter.apps.backoffice.llmtool.agents.chain import agent_chain_context
from smarter.apps.backoffice.llmtool.agents.toolkit import (
    AGENT_USER_AGENT,
    ANSWERED,
    FAILED,
    FUNCTION_NAME_PREFIX,
    INVALID,
    LIMIT_TEXT,
    MAXIMUM_FUNCTION_NAME_LENGTH,
    NO_ANSWER_TEXT,
    REFUSED,
    UNAVAILABLE_TEXT,
    AgentToolkit,
    AgentToolResult,
    agent_session_url,
    function_name_for,
    questions_asked,
)
from smarter.apps.backoffice.llmtool.toolkit import ToolCallAnswer, ToolWait
from smarter.apps.backoffice.prompt.contract.models import PromptChatApiPromptResult
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    tool_result_message,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientAgent
from smarter.apps.frontoffice.llmclient.prompting import (
    SmarterLLMClientPromptError,
    new_session,
)
from smarter.common.conf import smarter_settings
from smarter.lib import json
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase

SEND = "smarter.apps.frontoffice.llmclient.prompting.send_message"
"""The function that asks an agent, which the toolkit imports when it asks."""

ANSWER = "smarter.apps.frontoffice.llmclient.prompting.assistant_text"
"""The function that reads the agent's answer, which the toolkit imports when it asks."""

SETTINGS = "smarter.apps.backoffice.llmtool.agents.toolkit.smarter_settings"
"""The platform's settings, as the toolkit reads them."""


class TestAgentToolkit(TestAccountMixin):
    """Test the agent tools of one prompt."""

    def setUp(self):
        super().setUp()
        self.caller = self.new_llmclient("enrollment")
        self.agent = self.new_llmclient("registrar")
        self.link = LLMClientAgent.objects.create(llmclient=self.caller, agent=self.agent, description="Knows seats.")
        self.prompt = new_session(self.caller, "https://localhost/test/", "test")
        self.name = function_name_for(self.agent.name)

    def new_llmclient(self, role: str) -> LLMClient:
        """An LLMClient of the test's owner, deleted after the test with its sessions."""
        llmclient = LLMClient.objects.create(
            name=f"test_agents_{role}_{self.hash_suffix}", description=f"The {role}.", user_profile=self.user_profile
        )
        self.addCleanup(LLMClient.objects.filter(pk=llmclient.pk).delete)
        return llmclient

    def toolkit(self, asked: int = 0, maximum: int = 2) -> AgentToolkit:
        """The caller's toolkit, in a prompt of the caller."""
        links = LLMClientAgent.links_of(self.caller)
        return AgentToolkit(self.caller, self.prompt, links, max_per_conversation=maximum, asked=asked)

    def result(self, output: object) -> AgentToolResult:
        """The tool's result, as the LLM reads it."""
        return AgentToolResult.model_validate(output)

    def test_one_tool_for_each_agent(self):
        toolkit = self.toolkit()
        self.assertEqual(toolkit.offered(), [self.name])
        self.assertTrue(self.name.startswith(FUNCTION_NAME_PREFIX))
        tool = toolkit.tools[0]
        self.assertEqual(tool["function"]["name"], self.name)
        description = tool["function"]["description"]
        self.assertIn(self.agent.name, description)
        self.assertIn("Knows seats.", description)
        self.assertEqual(set(tool["function"]["parameters"]["properties"]), {"message"})

    def test_the_agents_own_description_by_default(self):
        self.link.description = ""
        self.link.save()
        description = self.toolkit().tools[0]["function"]["description"]
        self.assertIn("The registrar.", description)

    def test_what_the_harness_asks(self):
        """The agent's name is the tool's and its resource's, its budget applies, nobody waits, and nothing is cached."""
        toolkit = self.toolkit()
        self.assertTrue(toolkit.owns(self.name))
        self.assertFalse(toolkit.owns("smarter_agent_other"))
        self.assertEqual(toolkit.display_name(self.name), self.agent.name)
        self.assertEqual(toolkit.display_name("other"), "other")
        self.assertEqual(toolkit.resource_name(self.name), self.agent.name)
        self.assertIsNone(toolkit.resource_name("other"))
        self.assertEqual(toolkit.waits_for(self.name), ToolWait.NONE)
        self.assertEqual(toolkit.budget_resource(self.name), str(self.agent.record_locator))
        self.assertIsNone(toolkit.budget_resource("other"))
        self.assertFalse(toolkit.cacheable(self.name, ToolCallAnswer(output="x")))

    def test_an_agent_already_in_the_chain_is_not_offered(self):
        """A question never goes round in a circle: the registrar, asked by enrollment, may not ask enrollment."""
        with agent_chain_context(self.agent.pk), agent_chain_context(self.caller.pk):
            self.assertEqual(self.toolkit().offered(), [])

    def test_the_platforms_depth(self):
        """With depth 2, a chat's LLMClient asks, the one that it asks may ask, and a third may not."""
        other = self.new_llmclient("other")
        with agent_chain_context(other.pk), agent_chain_context(self.caller.pk):
            self.assertEqual(self.toolkit().offered(), [self.name])
        third = self.new_llmclient("third")
        with agent_chain_context(third.pk), agent_chain_context(other.pk), agent_chain_context(self.caller.pk):
            self.assertEqual(self.toolkit().offered(), [])
        off = smarter_settings.model_copy(update={"agent_max_depth": 0})
        with patch(SETTINGS, off):
            self.assertEqual(self.toolkit().offered(), [])

    def ask(self, answer: Optional[str] = "There are 3 seats.", toolkit: Optional[AgentToolkit] = None) -> tuple:
        """Ask the agent with a faked answer, and return the result, the record and the faked send_message."""
        toolkit = toolkit or self.toolkit()
        fake_result = PromptChatApiPromptResult.model_construct(status=200)
        with patch(SEND, return_value=fake_result) as send, patch(ANSWER, return_value=answer):
            answered = toolkit.answer(self.name, {"message": "Seats in AI 101?"})
        return self.result(answered.output), answered.record, send

    def test_a_question_is_answered(self):
        """The agent is asked the LLM's question, in a session of its own whose url names the asking session."""
        result, record, send = self.ask()
        self.assertEqual((result.status, result.answer), (ANSWERED, "There are 3 seats."))
        session = Prompt.objects.get(pk=record["agent_session_id"])
        self.assertEqual(record["agent_llmclient_id"], self.agent.pk)
        self.assertEqual((session.llmclient, session.user_agent), (self.agent, AGENT_USER_AGENT))
        self.assertEqual(session.url, agent_session_url(self.prompt.pk))
        self.assertNotIn("//api/", session.url)
        self.assertEqual(send.call_args.args, (session, "Seats in AI 101?"))

    def test_the_same_session_answers_again(self):
        """The agent remembers the conversation's earlier questions: one session for each asking conversation."""
        toolkit = self.toolkit()
        _, first, _ = self.ask(toolkit=toolkit)
        _, second, _ = self.ask(toolkit=toolkit)
        self.assertEqual(first["agent_session_id"], second["agent_session_id"])

    def test_the_conversations_limit(self):
        toolkit = self.toolkit(asked=1, maximum=2)
        self.ask(toolkit=toolkit)
        result, record, send = self.ask(toolkit=toolkit)
        self.assertEqual((result.status, result.message), (REFUSED, LIMIT_TEXT))
        self.assertIsNone(record["agent_session_id"])
        send.assert_not_called()

    def test_an_agent_that_the_owner_may_no_longer_read(self):
        with patch.object(AgentToolkit, "may_ask", return_value=False):
            result, _, send = self.ask()
        self.assertEqual((result.status, result.message), (REFUSED, UNAVAILABLE_TEXT))
        send.assert_not_called()

    def test_the_owner_may_read_its_own_agent(self):
        self.assertTrue(self.toolkit().may_ask(self.link))

    def test_a_failure_and_no_answer(self):
        result, _, _ = self.ask(answer=None)
        self.assertEqual((result.status, result.message), (FAILED, NO_ANSWER_TEXT))
        with patch(SEND, side_effect=SmarterLLMClientPromptError("The provider failed.")):
            output = self.toolkit().call(self.name, {"message": "Seats?"})
        result = self.result(output)
        self.assertEqual(result.status, FAILED)
        self.assertIn("The provider failed.", result.message)

    def test_invalid_calls(self):
        """An unknown agent, extra or missing arguments, a long question, or bad JSON: nothing is asked."""
        toolkit = self.toolkit()
        calls: list[tuple[str, object]] = [
            ("smarter_agent_unknown", {"message": "x"}),
            (self.name, {}),
            (self.name, {"message": "x", "extra": 1}),
            (self.name, {"message": "x" * 4001}),
            (self.name, "{not json"),
        ]
        with patch(SEND) as send:
            for name, arguments in calls:
                with self.subTest(name=name, arguments=str(arguments)[:40]):
                    output = toolkit.call(name, arguments)  # type: ignore[arg-type]
                    self.assertEqual(self.result(output).status, INVALID)
        send.assert_not_called()

    def test_the_function_name_fits_the_providers(self):
        name = function_name_for("x" * 100)
        self.assertEqual(len(name), MAXIMUM_FUNCTION_NAME_LENGTH)


class TestQuestionsAsked(SmarterTestBase):
    """Test counting a conversation's questions from its thread."""

    def test_only_answered_questions_count(self):
        name = function_name_for("registrar")
        answered: SmarterDictType = {"status": ANSWERED, "answer": "x"}
        refused: SmarterDictType = {"status": REFUSED}
        messages: list[SmarterThreadMessage] = [
            tool_result_message(json.dumps(answered), tool_call_id="1", name=name),
            tool_result_message(json.dumps(refused), tool_call_id="2", name=name),
            tool_result_message("not json", tool_call_id="3", name=name),
            tool_result_message('{"status": "answered"}', tool_call_id="4", name="smarter_action_send_email"),
        ]
        self.assertEqual(questions_asked(messages), 1)
