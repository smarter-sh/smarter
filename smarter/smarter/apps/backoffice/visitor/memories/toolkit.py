"""
The LLM's memory tools: one that saves a fact that the person told it, and one that deletes a fact.

The harness offers both tools in every prompt whose visitor the LLMClient remembers (see
:mod:`~smarter.apps.backoffice.visitor.memories.context`), and Smarter answers them itself. A change is queued for the
worker (:mod:`smarter.apps.backoffice.visitor.tasks.queue`), and the LLM is answered at once.

**Only the person's own messages can lead to a fact.** A web page, a file or an api's answer can carry text that is
written to steer the LLM, and a fact that such text planted would come back in every later chat session. So the harness
withdraws :data:`REMEMBER` as soon as any tool's result enters the prompt (:meth:`MemoryToolkit.withdraw_remember`), and
a call of it after that is refused. The person's message itself has passed the LLMClient's input Guardrails, and each
fact passes them again before it is saved, as the input that it will become in later prompts.

A fact is personal data, so nothing here logs it.
"""

from typing import Callable, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from smarter.apps.backoffice.llmtool.toolkit import ToolCallAnswer, ToolWait
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    tool_results_since_user,
)
from smarter.apps.backoffice.visitor.models.visitor_memory import MAXIMUM_MEMORY_LENGTH
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.openai.tools import arguments_of, function_tool, validation_errors
from smarter.lib.typing import SmarterDictType

from .context import VisitorMemories

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])

FUNCTION_NAME_PREFIX = "smarter_memory_"
"""The prefix of the memory tools' function names."""

REMEMBER = f"{FUNCTION_NAME_PREFIX}remember"
"""The tool that saves a fact."""

FORGET = f"{FUNCTION_NAME_PREFIX}forget"
"""The tool that deletes a fact."""

SAVED = "saved"
"""The status of a fact that was queued to be saved."""

FORGOTTEN = "forgotten"
"""The status of a fact that was queued to be deleted."""

REFUSED = "refused"
"""The status of a fact that wasn't saved, because a tool's result had entered the prompt or a Guardrail blocked it."""

INVALID = "invalid"
"""The status of a call that the LLM can correct: an unknown tool, wrong arguments, an empty fact or an unknown id."""

WITHDRAWN_TEXT = (
    "Nothing was saved. Facts are saved only from the person's own messages, before any tool's result, and this "
    "prompt has one. If the person wants it remembered, ask them to say so in a new message."
)
"""The answer to a call of :data:`REMEMBER` after a tool's result entered the prompt."""

BLOCKED_TEXT = "Nothing was saved: one of the LLMClient's Guardrails blocked the fact."
"""The answer to a call of :data:`REMEMBER` whose fact a Guardrail blocked."""


class RememberArguments(BaseModel):
    """The arguments of :data:`REMEMBER`."""

    model_config = ConfigDict(extra="forbid")

    fact: str = Field(
        min_length=1,
        max_length=MAXIMUM_MEMORY_LENGTH,
        description=(
            "The fact, as one short sentence about the person, in your own words, e.g. 'Prefers metric units.' or "
            "'Is studying for the AWS Solutions Architect exam.'"
        ),
    )


class ForgetArguments(BaseModel):
    """The arguments of :data:`FORGET`."""

    model_config = ConfigDict(extra="forbid")

    memoryId: int = Field(ge=1, description="The id of the fact, from the list of facts in your instructions.")


class MemoryToolResult(BaseModel):
    """What a memory tool tells the LLM."""

    status: Literal["saved", "forgotten", "refused", "invalid"] = Field(description="What happened.")
    message: str = Field(default="", description="Why nothing changed, or what to correct.")


TOOLS: dict[str, tuple[type[BaseModel], str]] = {
    REMEMBER: (
        RememberArguments,
        "Saves a fact that the person told you about themselves, which you will read in their later chats, e.g. a "
        "preference, a goal or their circumstances. Save only what they said, and what will help you later. Never "
        "save a secret, a password, or a fact about somebody else.",
    ),
    FORGET: (
        ForgetArguments,
        "Deletes one of the facts that you saved about the person, when they correct it or ask you to forget it.",
    ),
}
"""Each memory tool's function name, the model of its arguments, and what the LLM reads about it."""


def normalized_fact(text: str) -> str:
    """
    Return a fact on one line, with single spaces, so that it can't break the list that the LLM reads.

    :param text: The fact, as the LLM wrote it.
    :returns: The fact, stripped, with each run of whitespace, line breaks included, replaced by one space.
    """
    words = text.split()
    normalized = " ".join(words)
    return normalized


class MemoryToolkit:
    """
    The memory tools of one prompt, for one visitor.

    :param memories: The visitor's memories, which the prompt loaded.
    :param screen_fact: Runs the LLMClient's input Guardrails on a fact, and returns it, redacted if a Guardrail
        redacted it, or None if one blocked it.
    """

    def __init__(self, memories: VisitorMemories, screen_fact: Callable[[str], Optional[str]]):
        self.memories = memories
        self.screen_fact = screen_fact
        self.remember_withdrawn = False
        """Whether a tool's result entered the prompt, after which no fact is saved."""

    @property
    def tools(self) -> list[SmarterDictType]:
        """
        Return the memory tools that the LLM may call now, as the OpenAI api expects them.

        :returns: :data:`FORGET`, and :data:`REMEMBER` until it is withdrawn.
        """
        tools = []
        for name, (model, description) in TOOLS.items():
            if name == REMEMBER and self.remember_withdrawn:
                continue
            tools.append(function_tool(name, description, model))
        return tools

    def withdraw_remember(self) -> None:
        """Stop saving facts for the rest of the prompt, because a tool's result entered it."""
        if not self.remember_withdrawn:
            logger.debug("visitor %s: remember withdrawn after a tool's result", self.memories.visitor_id)
        self.remember_withdrawn = True

    def withdraw_after_tool_results(self, messages: list[SmarterThreadMessage]) -> list[str]:
        """
        Withdraw :data:`REMEMBER` once another tool's result entered the prompt since the person's last message.

        A tool's result may carry text that is written to steer the LLM, and a fact that it planted would come back in
        every later chat session, so facts are saved only from the person's own messages. A call of the tool after
        this is refused. See :class:`~smarter.apps.backoffice.llmtool.toolkit.WithdrawsTools`.

        :param messages: The prompt's thread.
        :returns: ``[REMEMBER]`` when it is withdrawn now, or an empty list.
        """
        if self.remember_withdrawn:
            return []
        results = tool_results_since_user(messages)
        others = []
        for name in results:
            if not self.owns(name):
                others.append(name)
        if not others:
            return []
        self.withdraw_remember()
        return [REMEMBER]

    def owns(self, function_name: str) -> bool:
        """
        Return whether a function is one of the memory tools.

        :param function_name: The function that the LLM called.
        :returns: True for the memory tools that this prompt offers.
        """
        return function_name in TOOLS

    def display_name(self, function_name: str) -> str:
        """
        Return a memory tool's function name, which is already the name that people see.

        :param function_name: The function that the LLM called.
        :returns: The function's name.
        """
        return function_name

    def resource_name(self, function_name: str) -> Optional[str]:
        """
        Return None: memory's tools belong to the LLMClient itself, not to a resource of their own.

        :param function_name: The function that the LLM called.
        :returns: None.
        """
        return None

    def waits_for(self, function_name: str, arguments: Optional[SmarterDictType] = None) -> ToolWait:
        """
        Return who must agree to a call before it runs: nobody, for a fact about the visitor.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments, or None if they aren't known yet.
        :returns: :attr:`~smarter.apps.backoffice.llmtool.toolkit.ToolWait.NONE`.
        """
        return ToolWait.NONE

    def budget_resource(self, function_name: str) -> Optional[str]:
        """
        Return None, since memory uses no resource that a budget applies to.

        :param function_name: The function that the LLM called.
        :returns: None.
        """
        return None

    def answer(self, function_name: str, arguments: SmarterDictType) -> ToolCallAnswer:
        """
        Answer a memory tool's call, which uses no resource and is charged to none.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments.
        :returns: The result.
        """
        output = self.call(function_name, arguments)
        return ToolCallAnswer(output=output)

    def cacheable(self, function_name: str, result: ToolCallAnswer) -> bool:
        """
        Return False: a memory tool writes, and its result belongs to one visitor.

        :param function_name: The function that the LLM called.
        :param result: The call's result.
        :returns: False.
        """
        return False

    def call(self, function_name: str, arguments: Union[SmarterDictType, str, None] = None) -> JsonValue:
        """
        Answer a call of one of the memory tools.

        :param function_name: The function that the LLM called.
        :param arguments: Its arguments, as a dict or a JSON string.
        :returns: A :class:`MemoryToolResult`, as JSON.
        """
        entry = TOOLS.get(function_name)
        if entry is None:
            return self.result(INVALID, f"{function_name} is not a memory tool.")
        model, _ = entry
        try:
            request = model.model_validate(arguments_of(arguments))
        except (ValueError, ValidationError) as e:
            message = str(e)
            if isinstance(e, ValidationError):
                message = "; ".join(validation_errors(e))
            return self.result(INVALID, message)
        if isinstance(request, RememberArguments):
            return self.remember(request.fact)
        if isinstance(request, ForgetArguments):
            return self.forget(request.memoryId)
        return self.result(INVALID, f"{function_name} is not a memory tool.")

    def remember(self, fact: str) -> JsonValue:
        """
        Save a fact, unless a tool's result entered the prompt, or a Guardrail blocks it.

        :param fact: The fact, as the LLM wrote it.
        :returns: A :class:`MemoryToolResult`, as JSON.
        """
        if self.remember_withdrawn:
            return self.result(REFUSED, WITHDRAWN_TEXT)
        normalized = normalized_fact(fact)
        if not normalized:
            return self.result(INVALID, "fact: the fact is empty.")
        screened = self.screen_fact(normalized)
        if screened is None:
            return self.result(REFUSED, BLOCKED_TEXT)
        # imported here, because the queue imports the tasks, which import this package.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.visitor.tasks.queue import (
            queue_save_visitor_memory,
        )

        memories = self.memories
        queue_save_visitor_memory(memories.visitor_id, memories.prompt_id, screened, memories.max_memories)
        logger.info("visitor %s: a fact was queued to be saved", memories.visitor_id)
        return self.result(SAVED, "")

    def forget(self, memory_id: int) -> JsonValue:
        """
        Delete one of the visitor's facts.

        :param memory_id: The fact's id, as the LLM read it.
        :returns: A :class:`MemoryToolResult`, as JSON.
        """
        # imported here, because the queue imports the tasks, which import this package.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.visitor.tasks.queue import (
            queue_delete_visitor_memory,
        )

        memories = self.memories
        if memory_id not in memories.ids():
            return self.result(INVALID, f"memoryId: the person has no fact with id {memory_id}.")
        queue_delete_visitor_memory(memories.visitor_id, memory_id)
        logger.info("visitor %s: fact %s was queued to be deleted", memories.visitor_id, memory_id)
        return self.result(FORGOTTEN, "")

    def result(self, status: str, message: str) -> JsonValue:
        """
        Return what a memory tool tells the LLM.

        :param status: What happened.
        :param message: Why nothing changed, or what to correct.
        :returns: A :class:`MemoryToolResult`, as JSON.
        """
        result = MemoryToolResult(status=status, message=message)  # type: ignore[arg-type]
        return result.model_dump(mode="json")


__all__ = [
    "BLOCKED_TEXT",
    "FORGET",
    "FUNCTION_NAME_PREFIX",
    "REMEMBER",
    "TOOLS",
    "WITHDRAWN_TEXT",
    "ForgetArguments",
    "MemoryToolResult",
    "MemoryToolkit",
    "RememberArguments",
    "normalized_fact",
]
