"""
Constants of the harness: limits on what it sends, and the texts that it puts in a conversation.

- :data:`OPENAI_TOOL_CHOICE`: the tool choice of every request that offers the LLM tools.
- :data:`MAX_REQUEST_ATTEMPTS`: the most times that one request is sent while the model's rejections teach Smarter
  what it accepts (:mod:`.completions`).
- :data:`MAX_HISTORY_CHARACTERS`: how much of a long conversation is sent to the LLM
  (:mod:`~smarter.apps.backoffice.harness.base.messages`).
- :data:`BLOCKED_MESSAGE_PLACEHOLDER`, :data:`BLOCKED_TOOL_RESULT_PLACEHOLDER` and
  :data:`BLOCKED_TOOL_CALL_PLACEHOLDER`: what replaces a message, a tool's result or a tool call's result that a
  guardrail blocked (:mod:`~smarter.apps.backoffice.harness.base.guardrails`), so
  that the blocked text never reaches the LLM. The LLM reads the last two in place of a tool's result, and carries on.
- :data:`MARKDOWN_SYSTEM_PROMPT`: the instructions about Markdown that every request's system prompt gets.

:func:`should_log` is the condition of each harness module's ``logger``: it logs only while the waffle switch
``PROMPT_LOGGING`` is on. What must always be logged, e.g. an unexpected error, goes through the module's
``base_logger``, which no switch silences.
"""

from smarter.lib.django import waffle


# pylint: disable=W0613
def should_log(level):
    """
    Return whether the harness logs: while the ``PROMPT_LOGGING`` waffle switch is on.

    :param level: The level of the log entry, unused.
    :returns: True if the switch is on.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PROMPT_LOGGING)


OPENAI_TOOL_CHOICE = "auto"
"""The ``tool_choice`` of every request that offers tools: the LLM decides whether to call one, and which."""

MAX_REQUEST_ATTEMPTS = 4
"""The most times that one request is sent while the vendor's rejections teach Smarter what its model accepts."""


MAX_HISTORY_CHARACTERS = 100_000
"""
The most characters of a prompt's message history that are sent to the LLM, about 25,000 tokens.

A chat's whole history is persisted, and without a limit every prompt would send all of it again,
so that a long chat grows slower and more expensive with each prompt. The oldest turns are left out
of the request first, never the system prompt or the current turn. See
:func:`~smarter.apps.backoffice.harness.utils.cap_message_history`.
"""

BLOCKED_MESSAGE_PLACEHOLDER = "[This message was blocked by a guardrail.]"
"""What replaces a user message that an input guardrail blocked, in the conversation's history."""

BLOCKED_TOOL_RESULT_PLACEHOLDER = (
    "[A guardrail blocked this tool's result, so it was withheld. Tell the user that the tool's answer could not "
    "be used.]"
)
"""What the LLM reads instead of a tool's result that a tool guardrail blocked."""

BLOCKED_TOOL_CALL_PLACEHOLDER = (
    "[A guardrail refused the arguments of this call, so it did not run. Don't call the tool again with the same "
    "arguments. Tell the user that the tool could not be used.]"
)
"""What the LLM reads instead of the result of a tool call whose arguments an arguments guardrail blocked."""

MARKDOWN_SYSTEM_PROMPT = (
    "Your responses are displayed in a chat window that renders GitHub flavored Markdown: headings, bold, "
    "italics, strikethrough, lists, tables, block quotes, inline code, fenced code blocks, links and images. "
    "Use Markdown when it makes a response clearer, and name the language of each fenced code block. "
    "It also typesets math written in LaTeX: \\( ... \\) for inline math, and \\[ ... \\] or $$ ... $$ for a "
    "displayed equation. A single dollar sign is not math, so never use $ ... $ for math. "
    "It draws a fenced code block whose language is mermaid as a Mermaid diagram, such as a flowchart, "
    "sequence diagram, class diagram, state diagram or entity relationship diagram. Draw one when a "
    "process, architecture or set of relationships is easier to understand as a picture, and keep its "
    "syntax simple: quote labels that contain punctuation. "
    "The chat window does not render HTML, so do not use it. "
    "To show an image, use Markdown image syntax, ![description](https://...), but only with an image url "
    "that the user gave you or that a tool returned. NEVER invent an image url, because a broken image "
    "looks worse than no image."
)
"""
Added to the system prompt of every request, so that the LLM knows what the chat window renders.

It is the single source of the chat window's rendering rules, so an LLMClient's ``defaultSystemRole``
need not repeat them, and should only describe the formatting that suits its own persona.

It is added to the request's messages only (see :attr:`SmarterHarness.openai_messages`), and is
never saved in the conversation's history, nor displayed in the chat.
"""
