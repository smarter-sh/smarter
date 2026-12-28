"""
The LLM's action tools, with which it does something outside the chat, e.g. send an email or post to Slack.

The harness offers them in every prompt of an LLMClient whose manifest has ``spec.config.actions``, and Smarter answers
them itself. **The manifest says where each action goes**, e.g. the addresses that an email goes to, or the Slack
channel, one of those that the platform's operator allows, and the LLM writes
only what it says. So a web page, a file or an api's answer that carries text written to steer the LLM can make it
write a message, but never send one to anybody the manifest doesn't name.

Each action passes the LLMClient's guardrails before it is queued: its arguments, as every tool call's do, and its
text, as the reply that it is. The worker sends it (:mod:`smarter.apps.backoffice.llmtool.tasks.actions`), and the LLM
is told that it was queued. ``spec.config.actions.maxPerConversation`` caps the actions of one conversation, counted
from the results in its thread, so no table keeps count.

An action is text that the LLM wrote for someone, so nothing here logs it.
"""

from typing import Callable, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from smarter.apps.backoffice.llmtool.toolkit import ToolCallAnswer, ToolWait
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    role_of,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.actions import (
    SAMLLMClientSpecConfigActions,
)
from smarter.common.conf import smarter_settings
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text
from smarter.lib.openai.tools import arguments_of, function_tool, validation_errors
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])

FUNCTION_NAME_PREFIX = "smarter_action_"
"""The prefix of the action tools' function names."""

SEND_EMAIL = f"{FUNCTION_NAME_PREFIX}send_email"
"""The tool that sends an email to the manifest's addresses."""

EMAIL_RESOURCE_NAME = "email"
"""The resource that people see for :data:`SEND_EMAIL`, e.g. on a request for approval."""

POST_TO_SLACK = f"{FUNCTION_NAME_PREFIX}post_to_slack"
"""The tool that posts a message to the manifest's Slack channel."""

SLACK_RESOURCE_NAME = "slack"
"""The resource that people see for :data:`POST_TO_SLACK`, e.g. on a request for approval."""

MAXIMUM_SUBJECT_LENGTH = 200
"""The longest subject that the LLM may write."""

MAXIMUM_BODY_LENGTH = 20_000
"""The longest text that the LLM may write in one email."""

MAXIMUM_SLACK_TEXT_LENGTH = 4_000
"""The longest text that the LLM may write in one Slack message."""

QUEUED = "queued"
"""The status of an action that a worker will carry out."""

REFUSED = "refused"
"""The status of an action that a limit or a Guardrail refused."""

INVALID = "invalid"
"""The status of an action whose arguments are not valid."""

LIMIT_TEXT = (
    "Nothing was sent: this conversation has taken the most actions that the LLMClient allows. Tell the person that "
    "you can't send it, and what it would have said."
)
"""The answer to an action past ``spec.config.actions.maxPerConversation``."""

BLOCKED_TEXT = "Nothing was sent: one of the LLMClient's Guardrails blocked the text."
"""The answer to an action whose text a Guardrail blocked."""


class SendEmailArguments(BaseModel):
    """The arguments of :data:`SEND_EMAIL`."""

    model_config = ConfigDict(extra="forbid")

    subject: str = Field(
        min_length=1,
        max_length=MAXIMUM_SUBJECT_LENGTH,
        description="The email's subject, one short line that says what it is about.",
    )
    body: str = Field(
        min_length=1,
        max_length=MAXIMUM_BODY_LENGTH,
        description="The email's text, in plain text, complete, as its readers will read it.",
    )


class PostToSlackArguments(BaseModel):
    """The arguments of :data:`POST_TO_SLACK`."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(
        min_length=1,
        max_length=MAXIMUM_SLACK_TEXT_LENGTH,
        description="The message, in plain text, complete, as the channel's members will read it.",
    )


class ActionToolResult(BaseModel):
    """What an action tool tells the LLM."""

    status: Literal["queued", "refused", "invalid"] = Field(description="What happened.")
    message: str = Field(default="", description="Why nothing was sent, or what to correct.")


TOOLS: dict[str, tuple[type[BaseModel], str]] = {
    SEND_EMAIL: (
        SendEmailArguments,
        "Sends an email to the people who handle this assistant's requests. You write its subject and text; the "
        "addresses are set for you. Send it only when the person asks for something that those people must act on, "
        "and include everything that they need, e.g. the person's request and the details that they gave.",
    ),
    POST_TO_SLACK: (
        PostToSlackArguments,
        "Posts a message to the Slack channel of the people who handle this assistant's requests. You write its "
        "text; the channel is set for you. Post only when the person asks for something that those people must act "
        "on, and include everything that they need, e.g. the person's request and the details that they gave.",
    ),
}
"""Each action tool's function name, the model of its arguments, and what the LLM reads about it."""


def actions_taken(messages: list[SmarterThreadMessage]) -> int:
    """
    Return how many actions a conversation took: the results of action tools in its thread that say they were queued.

    :param messages: The conversation's thread.
    :returns: The count.
    """
    taken = 0
    for message in messages:
        if role_of(message) != OpenAIMessageKeys.TOOL_MESSAGE_KEY:
            continue
        fields = dict(message)
        name = fields.get(OpenAIMessageKeys.MESSAGE_NAME_KEY)
        if name not in TOOLS:
            continue
        text = content_text(content_of(message))
        try:
            result = json.loads(text)
        except json.JSONDecodeError:
            continue
        if isinstance(result, dict) and result.get("status") == QUEUED:
            taken += 1
    return taken


class ActionToolkit:
    """
    The action tools of one prompt, for one LLMClient.

    :param llmclient_id: The LLMClient's id, whose manifest the worker reads again when it sends.
    :param prompt_id: The id of the prompt that takes the actions, which the worker's record names.
    :param settings: The LLMClient's ``spec.config.actions``.
    :param taken: How many actions the conversation took before this prompt: see :func:`actions_taken`.
    :param screen_text: Runs the LLMClient's output Guardrails on an action's text, and returns it, redacted if a
        Guardrail redacted it, or None if one blocked it.
    """

    def __init__(
        self,
        llmclient_id: int,
        prompt_id: Optional[int],
        settings: SAMLLMClientSpecConfigActions,
        taken: int,
        screen_text: Callable[[str], Optional[str]],
    ):
        self.llmclient_id = llmclient_id
        self.prompt_id = prompt_id
        self.settings = settings
        self.taken = taken
        self.screen_text = screen_text

    def offered(self) -> list[str]:
        """
        Return the function names of the action tools that the manifest sets up.

        A Slack channel that the platform's operator no longer allows is left out.

        :returns: :data:`SEND_EMAIL` when the manifest has ``email``, and :data:`POST_TO_SLACK` when it has ``slack``.
        """
        names = []
        if self.settings.email is not None:
            names.append(SEND_EMAIL)
        slack = self.settings.slack
        if slack is not None and slack.channel in smarter_settings.subsystem_slack_action_channels:
            names.append(POST_TO_SLACK)
        return names

    @property
    def tools(self) -> list[SmarterDictType]:
        """
        Return the action tools that the LLM may call, as the OpenAI api expects them.

        :returns: The tools of :meth:`offered`.
        """
        tools = []
        for name in self.offered():
            model, description = TOOLS[name]
            tools.append(function_tool(name, description, model))
        return tools

    def owns(self, function_name: str) -> bool:
        """
        Return whether a function is one of this toolkit's.

        See :class:`~smarter.apps.backoffice.llmtool.toolkit.Toolkit`.

        :param function_name: The function that the LLM called.
        :returns: True for the action tools that this prompt offers.
        """
        return function_name in self.offered()

    def display_name(self, function_name: str) -> str:
        """
        Return an action tool's function name, which is already the name that people see.

        :param function_name: The function that the LLM called.
        :returns: The function's name.
        """
        return function_name

    def resource_name(self, function_name: str) -> Optional[str]:
        """
        Return the channel that an action goes through, so that ``spec.config.approval.tools`` can name its tool.

        :param function_name: The function that the LLM called.
        :returns: :data:`EMAIL_RESOURCE_NAME` for :data:`SEND_EMAIL`, :data:`SLACK_RESOURCE_NAME` for
            :data:`POST_TO_SLACK`, or None for any other function.
        """
        if function_name == SEND_EMAIL:
            return EMAIL_RESOURCE_NAME
        if function_name == POST_TO_SLACK:
            return SLACK_RESOURCE_NAME
        return None

    def waits_for(self, function_name: str, arguments: Optional[SmarterDictType] = None) -> ToolWait:
        """
        Return who must agree to a call before it runs: nobody, unless the LLMClient's approval settings name it.

        The operator set up the channel, and the manifest fixed where the action goes, so an action needs no one's
        agreement of its own. ``spec.config.approval.tools`` may still require an approver, as for any tool.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments, or None if they aren't known yet.
        :returns: :attr:`~smarter.apps.backoffice.llmtool.toolkit.ToolWait.NONE`.
        """
        return ToolWait.NONE

    def budget_resource(self, function_name: str) -> Optional[str]:
        """
        Return None: an action uses no resource that a budget applies to.

        :param function_name: The function that the LLM called.
        :returns: None.
        """
        return None

    def answer(self, function_name: str, arguments: SmarterDictType) -> ToolCallAnswer:
        """
        Answer an action tool's call, which uses no resource and is charged to none.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments.
        :returns: The result.
        """
        output = self.call(function_name, arguments)
        return ToolCallAnswer(output=output)

    def cacheable(self, function_name: str, result: ToolCallAnswer) -> bool:
        """
        Return False: an action does something each time that it runs.

        :param function_name: The function that the LLM called.
        :param result: The call's result.
        :returns: False.
        """
        return False

    def call(self, function_name: str, arguments: Union[SmarterDictType, str, None] = None) -> JsonValue:
        """
        Answer a call of one of the action tools.

        :param function_name: The function that the LLM called.
        :param arguments: Its arguments, as a dict or a JSON string.
        :returns: An :class:`ActionToolResult`, as JSON.
        """
        if function_name not in self.offered():
            return self.result(INVALID, f"{function_name} is not an action of this assistant.")
        model, _ = TOOLS[function_name]
        try:
            request = model.model_validate(arguments_of(arguments))
        except (ValueError, ValidationError) as e:
            message = str(e)
            if isinstance(e, ValidationError):
                message = "; ".join(validation_errors(e))
            return self.result(INVALID, message)
        if self.taken >= self.settings.maxPerConversation:
            logger.info("llmclient %s: an action past the conversation's limit was refused", self.llmclient_id)
            return self.result(REFUSED, LIMIT_TEXT)
        if isinstance(request, SendEmailArguments):
            return self.send_email(request)
        if isinstance(request, PostToSlackArguments):
            return self.post_to_slack(request)
        return self.result(INVALID, f"{function_name} is not an action of this assistant.")

    def send_email(self, request: SendEmailArguments) -> JsonValue:
        """
        Queue an email to the manifest's addresses, unless a Guardrail blocks its subject or text.

        :param request: The subject and text that the LLM wrote.
        :returns: An :class:`ActionToolResult`, as JSON.
        """
        subject = self.screen_text(request.subject)
        body = self.screen_text(request.body)
        if subject is None or body is None:
            return self.result(REFUSED, BLOCKED_TEXT)
        # one line, so that the LLM can't add a header to the email.
        one_line_subject = " ".join(subject.split())
        # imported here, because the queue imports the tasks, which import this package.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.llmtool.tasks.queue import queue_send_action_email

        queue_send_action_email(self.llmclient_id, self.prompt_id, one_line_subject, body)
        self.taken += 1
        logger.info("llmclient %s: an email was queued", self.llmclient_id)
        return self.result(QUEUED, "")

    def post_to_slack(self, request: PostToSlackArguments) -> JsonValue:
        """
        Queue a message to the manifest's Slack channel, unless a Guardrail blocks its text.

        :param request: The text that the LLM wrote.
        :returns: An :class:`ActionToolResult`, as JSON.
        """
        text = self.screen_text(request.text)
        if text is None:
            return self.result(REFUSED, BLOCKED_TEXT)
        # imported here, because the queue imports the tasks, which import this package.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.llmtool.tasks.queue import (
            queue_post_action_slack_message,
        )

        queue_post_action_slack_message(self.llmclient_id, self.prompt_id, text)
        self.taken += 1
        logger.info("llmclient %s: a Slack message was queued", self.llmclient_id)
        return self.result(QUEUED, "")

    def result(self, status: str, message: str) -> JsonValue:
        """
        Return what an action tool tells the LLM.

        :param status: What happened.
        :param message: Why nothing was sent, or what to correct.
        :returns: An :class:`ActionToolResult`, as JSON.
        """
        result = ActionToolResult(status=status, message=message)  # type: ignore[arg-type]
        return result.model_dump(mode="json")


__all__ = [
    "BLOCKED_TEXT",
    "EMAIL_RESOURCE_NAME",
    "FUNCTION_NAME_PREFIX",
    "LIMIT_TEXT",
    "MAXIMUM_BODY_LENGTH",
    "MAXIMUM_SLACK_TEXT_LENGTH",
    "POST_TO_SLACK",
    "MAXIMUM_SUBJECT_LENGTH",
    "SEND_EMAIL",
    "SLACK_RESOURCE_NAME",
    "TOOLS",
    "ActionToolResult",
    "ActionToolkit",
    "PostToSlackArguments",
    "SendEmailArguments",
    "actions_taken",
]
