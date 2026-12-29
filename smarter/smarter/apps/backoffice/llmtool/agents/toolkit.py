"""
The LLM's agent tools, with which it asks another LLMClient a question.

For example, an enrollment assistant asks the registrar's assistant whether a course has seats left.

The harness offers one tool for each LLMClient that the manifest's ``spec.config.agents`` lists, its agent, and Smarter
answers it by prompting the agent in-process, as an Orchestrator's step does (ADR-037):
:func:`~smarter.apps.frontoffice.llmclient.prompting.in_process.send_message`, as the agent's owner, so the agent's own
tools, guardrails, budgets and journal apply, and the agent is charged for its answer. Its budget must allow the
question before it is asked. **The agent reads only the question that the LLM wrote**: not the conversation, nor
anything that Smarter knows about the person in the chat. Its answer comes back as the tool's result, which the asking
LLMClient's tool guardrails screen, as every tool result.

The agent answers in a session of its own, one for each conversation of the LLMClient that asks, so that it remembers
the questions that it was asked before in the same chat. The session's url names the asking session, and the asking
session's record of the tool call names the agent's session, so either leads to the other.

Three limits keep the questions in check:

- ``spec.config.agents.maxPerConversation`` caps the questions of one conversation, counted from the answers in its
  thread, so no table keeps count;
- an LLMClient that the prompt already passed through is never offered, so no question goes round in a circle; and
- the platform's ``smarter_settings.agent_max_depth`` caps how many LLMClients one prompt passes a question through.

See :mod:`smarter.apps.backoffice.llmtool.agents.chain`. A question and its answer are text that people wrote and an LLM
answered, so nothing here logs them.
"""

from typing import TYPE_CHECKING, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from smarter.apps.backoffice.llmtool.toolkit import ToolCallAnswer, ToolWait
from smarter.apps.backoffice.mcpserver.services.acting_user import current_acting_user
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    role_of,
)
from smarter.common.conf import smarter_settings
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text
from smarter.lib.openai.tools import arguments_of, function_tool, validation_errors
from smarter.lib.typing import SmarterDictType

from .chain import current_agent_chain

if TYPE_CHECKING:
    from smarter.apps.backoffice.prompt.models import Prompt
    from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientAgent

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])

FUNCTION_NAME_PREFIX = "smarter_agent_"
"""The prefix of the agent tools' function names, which end with the agent's name."""

MAXIMUM_FUNCTION_NAME_LENGTH = 64
"""The longest function name that LLM providers accept."""

MAXIMUM_MESSAGE_LENGTH = 4_000
"""The longest question that the LLM may ask an agent."""

AGENT_USER_AGENT = "smarter-agent"
"""The user agent of an agent's sessions, which says that another LLMClient opened them."""

ANSWERED = "answered"
"""The status of a question that the agent answered."""

REFUSED = "refused"
"""The status of a question that was not asked, because of a limit, a Guardrail or a permission."""

FAILED = "failed"
"""The status of a question whose prompt failed."""

INVALID = "invalid"
"""The status of a question whose arguments are not valid."""

LIMIT_TEXT = (
    "Nothing was asked: this conversation has asked the most questions of other assistants that the LLMClient "
    "allows. Answer with what you know."
)
"""The answer to a question past ``spec.config.agents.maxPerConversation``."""

UNAVAILABLE_TEXT = "Nothing was asked: this assistant is no longer available. Answer with what you know."
"""The answer to a question of an agent that the asking LLMClient's owner may no longer read."""

NO_ANSWER_TEXT = "The assistant gave no answer."
"""The answer when the agent's LLM answered with no text."""


class AskAgentArguments(BaseModel):
    """The arguments of an agent tool."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(
        min_length=1,
        max_length=MAXIMUM_MESSAGE_LENGTH,
        description=(
            "Your question, complete: the assistant sees nothing else of this conversation, so include every "
            "detail that it needs to answer."
        ),
    )


class AgentToolResult(BaseModel):
    """What an agent tool tells the LLM."""

    status: Literal["answered", "refused", "failed", "invalid"] = Field(description="What happened.")
    answer: str = Field(default="", description="The assistant's answer.")
    message: str = Field(default="", description="Why there is no answer, or what to correct.")


def function_name_for(agent_name: str) -> str:
    """
    Return the function name of the tool that asks an agent: the prefix and the agent's name.

    :param agent_name: The agent's name, e.g. ``stackademy_registrar``.
    :returns: The function name, e.g. ``smarter_agent_stackademy_registrar``, cut to the length that providers accept.
    """
    name = f"{FUNCTION_NAME_PREFIX}{agent_name}"
    return name[:MAXIMUM_FUNCTION_NAME_LENGTH]


def questions_asked(messages: list[SmarterThreadMessage]) -> int:
    """
    Return how many questions a conversation asked agents: the results of agent tools in its thread that were answered.

    :param messages: The conversation's thread.
    :returns: The count.
    """
    asked = 0
    for message in messages:
        if role_of(message) != OpenAIMessageKeys.TOOL_MESSAGE_KEY:
            continue
        fields = dict(message)
        name = fields.get(OpenAIMessageKeys.MESSAGE_NAME_KEY)
        if not isinstance(name, str) or not name.startswith(FUNCTION_NAME_PREFIX):
            continue
        text = content_text(content_of(message))
        try:
            result = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(result, dict) and result.get("status") == ANSWERED:
            asked += 1
    return asked


def agent_session_url(asking_prompt_id: int) -> str:
    """
    Return the url of an agent's session, which names the session of the LLMClient that asks it.

    :param asking_prompt_id: The id of the asking session, a :class:`~smarter.apps.backoffice.prompt.models.Prompt`.
    :returns: The url, e.g. ``https://platform.example.com/api/v1/prompt/sessions/42/agents/``.
    """
    # environment_url ends with a slash on some platforms, e.g. http://localhost:9357/, so it is removed first.
    environment_url = smarter_settings.environment_url.rstrip("/")
    url = f"{environment_url}/api/v1/prompt/sessions/{asking_prompt_id}/agents/"
    return url


class AgentToolkit:
    """
    The agent tools of one prompt, for one LLMClient.

    :param llmclient: The LLMClient that asks.
    :param prompt: The asking session, whose conversation the agents' sessions belong to, or None.
    :param links: The LLMClient's links to its agents.
    :param max_per_conversation: ``spec.config.agents.maxPerConversation``.
    :param asked: How many questions the conversation asked before this prompt: see :func:`questions_asked`.
    """

    def __init__(
        self,
        llmclient: "LLMClient",
        prompt: Optional["Prompt"],
        links: list["LLMClientAgent"],
        max_per_conversation: int,
        asked: int,
    ):
        self.llmclient = llmclient
        self.prompt = prompt
        self.max_per_conversation = max_per_conversation
        self.asked = asked
        self.agents: dict[str, "LLMClientAgent"] = {}
        chain = current_agent_chain()
        if not chain or chain[-1] != llmclient.pk:
            # a prompt outside prompt_context(), e.g. in a test, still counts its own LLMClient.
            chain = chain + (llmclient.pk,)
        # the LLMClients that the question passed through before this one, beyond the chat's own.
        depth = len(chain) - 1
        if depth >= smarter_settings.agent_max_depth:
            return
        for link in links:
            if link.agent_id in chain:  # type: ignore[attr-defined]
                continue
            self.agents[function_name_for(link.agent.name)] = link

    def offered(self) -> list[str]:
        """
        Return the function names of the agent tools that this prompt offers.

        :returns: One for each agent that the chain and the platform's depth allow.
        """
        return list(self.agents)

    @property
    def tools(self) -> list[SmarterDictType]:
        """
        Return the agent tools that the LLM may call, as the OpenAI api expects them.

        :returns: The tools of :meth:`offered`.
        """
        tools = []
        for name, link in self.agents.items():
            tools.append(function_tool(name, self.description_of(link), AskAgentArguments))
        return tools

    def description_of(self, link: "LLMClientAgent") -> str:
        """
        Return what the LLM reads about an agent's tool: who the agent is, what it knows, and how to ask it.

        :param link: The link to the agent.
        :returns: The tool's description.
        """
        agent = link.agent
        about = link.description or agent.description or ""
        text = f"Asks {agent.name}, another AI assistant, a question, and returns its answer."
        if about:
            text = f"{text} {about}"
        text = (
            f"{text} It sees only your message, not this conversation, so include every detail that it needs. Ask "
            "it only what it knows better than you."
        )
        return text

    def owns(self, function_name: str) -> bool:
        """
        Return whether a function is one of this toolkit's.

        See :class:`~smarter.apps.backoffice.llmtool.toolkit.Toolkit`.

        :param function_name: The function that the LLM called.
        :returns: True for the agent tools that this prompt offers.
        """
        return function_name in self.agents

    def display_name(self, function_name: str) -> str:
        """
        Return the name of the agent that a tool asks, which people know it by.

        :param function_name: The function that the LLM called.
        :returns: The agent's name, or the function's name if it is no tool of this toolkit's.
        """
        link = self.agents.get(function_name)
        if link is None:
            return function_name
        return link.agent.name

    def resource_name(self, function_name: str) -> Optional[str]:
        """
        Return the agent's name, so that ``spec.config.approval.tools`` can name its tool.

        :param function_name: The function that the LLM called.
        :returns: The agent's name, or None for any other function.
        """
        link = self.agents.get(function_name)
        if link is None:
            return None
        return link.agent.name

    def waits_for(self, function_name: str, arguments: Optional[SmarterDictType] = None) -> ToolWait:
        """
        Return who must agree to a question before it is asked.

        Nobody must, unless the LLMClient's approval settings name the agent.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments, or None if they aren't known yet.
        :returns: :attr:`~smarter.apps.backoffice.llmtool.toolkit.ToolWait.NONE`.
        """
        return ToolWait.NONE

    def budget_resource(self, function_name: str) -> Optional[str]:
        """
        Return the agent's record locator: its budget must allow the question, since the agent is charged for it.

        :param function_name: The function that the LLM called.
        :returns: The agent's record locator, or None for any other function.
        """
        link = self.agents.get(function_name)
        if link is None:
            return None
        return str(link.agent.record_locator)

    def answer(self, function_name: str, arguments: SmarterDictType) -> ToolCallAnswer:
        """
        Answer an agent tool's call, and say in its record which agent answered, in which session.

        The agent's prompt charges the agent itself, so the call names no resource to charge again.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments.
        :returns: The result, and the record.
        """
        output, session_id = self.ask(function_name, arguments)
        record: SmarterDictType = {}
        link = self.agents.get(function_name)
        if link is not None:
            record["agent_llmclient_id"] = link.agent_id  # type: ignore[attr-defined]
            record["agent_session_id"] = session_id
        return ToolCallAnswer(output=output, record=record)

    def cacheable(self, function_name: str, result: ToolCallAnswer) -> bool:
        """
        Return False: an agent's answer depends on its own tools and conversation, which may change.

        :param function_name: The function that the LLM called.
        :param result: The call's result.
        :returns: False.
        """
        return False

    def call(self, function_name: str, arguments: Union[SmarterDictType, str, None] = None) -> JsonValue:
        """
        Answer a call of one of the agent tools, as the harness's available functions do.

        :param function_name: The function that the LLM called.
        :param arguments: Its arguments, as a dict or a JSON string.
        :returns: An :class:`AgentToolResult`, as JSON.
        """
        output, _ = self.ask(function_name, arguments)
        return output

    def ask(
        self, function_name: str, arguments: Union[SmarterDictType, str, None] = None
    ) -> tuple[JsonValue, Optional[int]]:
        """
        Ask an agent the LLM's question, unless the conversation's limit or the agent's availability forbids it.

        :param function_name: The function that the LLM called.
        :param arguments: Its arguments, as a dict or a JSON string.
        :returns: An :class:`AgentToolResult`, as JSON, and the id of the agent's session, or None if none was asked.
        """
        link = self.agents.get(function_name)
        if link is None:
            return self.result(INVALID, message=f"{function_name} is not an assistant that you may ask."), None
        try:
            request = AskAgentArguments.model_validate(arguments_of(arguments))
        except (ValueError, ValidationError) as e:
            message = str(e)
            if isinstance(e, ValidationError):
                message = "; ".join(validation_errors(e))
            return self.result(INVALID, message=message), None
        if self.asked >= self.max_per_conversation:
            logger.info("llmclient %s: a question past the conversation's limit was refused", self.llmclient.pk)
            return self.result(REFUSED, message=LIMIT_TEXT), None
        if not self.may_ask(link):
            logger.warning(
                "llmclient %s: its owner may no longer read agent %s", self.llmclient.pk, link.agent_id  # type: ignore[attr-defined]
            )
            return self.result(REFUSED, message=UNAVAILABLE_TEXT), None
        session = self.session_of(link)
        # imported here: the prompting package imports the harness, which imports this toolkit.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.prompting import (
            SmarterLLMClientPromptError,
            assistant_text,
            send_message,
        )

        self.asked += 1
        try:
            result = send_message(session, request.message, acting=current_acting_user())
        except SmarterLLMClientPromptError as e:
            logger.info("llmclient %s: agent %s failed", self.llmclient.pk, link.agent_id)  # type: ignore[attr-defined]
            return self.result(FAILED, message=str(e)), session.pk
        text = assistant_text(result)
        if not text:
            return self.result(FAILED, message=NO_ANSWER_TEXT), session.pk
        logger.info("llmclient %s: agent %s answered", self.llmclient.pk, link.agent_id)  # type: ignore[attr-defined]
        return self.result(ANSWERED, answer=text), session.pk

    def may_ask(self, link: "LLMClientAgent") -> bool:
        """
        Return whether the asking LLMClient's owner may still read the agent, as applying the manifest required.

        :param link: The link to the agent.
        :returns: True if the owner may read it.
        """
        # imported here, so that loading this module doesn't load the LLMClient models.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.frontoffice.llmclient.models import LLMClient

        owner_profile = self.llmclient.user_profile
        if owner_profile is None:
            return False
        agents = LLMClient.objects.filter(pk=link.agent_id)  # type: ignore[attr-defined]
        readable = agents.with_read_permission_for(owner_profile.user)  # type: ignore[attr-defined]
        return bool(readable.exists())

    def session_of(self, link: "LLMClientAgent") -> "Prompt":
        """
        Return the agent's session for this conversation: the one that it answered in before, or a new one.

        :param link: The link to the agent.
        :returns: The session, owned by the agent's owner.
        """
        # imported here, so that loading this module doesn't load the prompt's models and the prompting package.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.prompt.models import Prompt
        from smarter.apps.frontoffice.llmclient.prompting import new_session

        asking_id = self.prompt.pk if self.prompt is not None else 0
        url = agent_session_url(asking_id)
        if self.prompt is not None:
            earlier = Prompt.objects.filter(llmclient=link.agent, user_agent=AGENT_USER_AGENT, url=url)
            session = earlier.order_by("-pk").first()
            if session is not None:
                return session
        session = new_session(link.agent, url, AGENT_USER_AGENT)
        return session

    def result(self, status: str, answer: str = "", message: str = "") -> JsonValue:
        """
        Return what an agent tool tells the LLM.

        :param status: What happened.
        :param answer: The agent's answer.
        :param message: Why there is no answer, or what to correct.
        :returns: An :class:`AgentToolResult`, as JSON.
        """
        result = AgentToolResult(status=status, answer=answer, message=message)  # type: ignore[arg-type]
        return result.model_dump(mode="json")


__all__ = [
    "AGENT_USER_AGENT",
    "ANSWERED",
    "FAILED",
    "FUNCTION_NAME_PREFIX",
    "INVALID",
    "LIMIT_TEXT",
    "MAXIMUM_FUNCTION_NAME_LENGTH",
    "MAXIMUM_MESSAGE_LENGTH",
    "NO_ANSWER_TEXT",
    "REFUSED",
    "UNAVAILABLE_TEXT",
    "AgentToolResult",
    "AgentToolkit",
    "AskAgentArguments",
    "agent_session_url",
    "function_name_for",
    "questions_asked",
]
