"""
Consult the LLMClient's Interview at the moments of a prompt at which it takes part.

An Interview is a survey, quiz, order, booking or form that an LLMClient holds with each person. While one waits or is
under way, Smarter answers the prompt itself, with the Interview's next step or its result, and calls the LLM only
where the Interview needs it.

The Interview app implements all of that, in :mod:`smarter.apps.frontoffice.interview.runner`. It is a front-office app,
which the harness never imports, so this module declares what the harness asks of an Interview, as the
:class:`PromptInterview` protocol, and :class:`InterviewsMixin` loads the implementation by its dotted path
(:data:`INTERVIEW_LOADER`), as the toolkits are loaded (ADR-050, ADR-056).
"""

from functools import cached_property
from typing import Callable, Optional, Protocol

from django.utils.module_loading import import_string
from openai.types.chat.chat_completion import ChatCompletion

from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiContentChoiceAnswer,
    PromptChatApiInterviewProgress,
)

from .confirmations import (
    ConfirmationsMixin,
)

INTERVIEW_LOADER = "smarter.apps.frontoffice.interview.runner.load_runner"
"""The dotted path of the function that returns the prompt's Interview, which takes the prompt's harness."""


class InterviewTurn(Exception):
    """
    Raised when Smarter answers a prompt with an Interview's step or result, so that the LLM is not called.

    :param response: Smarter's reply.
    """

    def __init__(self, response: ChatCompletion):
        super().__init__(response.id)
        self.response = response


class PromptInterview(Protocol):
    """
    What the harness asks of the Interview of the prompt's LLMClient, in the order of a prompt's lifecycle.

    An LLMClient without an Interview has one too, which never waits, and changes nothing.
    """

    @property
    def progress(self) -> Optional[PromptChatApiInterviewProgress]:
        """How far the person is through the run, for the prompt's response."""
        ...

    def is_held(self) -> bool:
        """
        Return whether the prompt's LLMClient holds an Interview with this person.

        :returns: False for an LLMClient without one, and for a prompt that another LLMClient asked.
        """
        ...

    def waits(self) -> bool:
        """
        Load the session's run, and return whether the Interview has yet to start, or is under way.

        :returns: False for an LLMClient without an Interview, and once the session's run is over.
        """
        ...

    def personalization_paused(self) -> bool:
        """
        Return whether the visitor's profile is left out of the prompt, because the Interview isn't over.

        :returns: True while the Interview waits or is under way.
        """
        ...

    def answer_prompt(self, answer: Optional[PromptChatApiContentChoiceAnswer]) -> None:
        """
        Answer the prompt with the Interview's next step, or its result, once the input Guardrails have screened it.

        :param answer: The request's answer to the step that waits, if it has one.
        :raises InterviewTurn: With Smarter's reply, unless the LLM answers this message.
        """
        ...

    def offer_cart_tools(self) -> None:
        """Offer the LLM the tools of an order's cart, while its cart step waits."""
        ...

    def after_tool_calls(self) -> None:
        """
        Continue the Interview after a round of the LLM's tool calls, one of which may have checked out the cart.

        :raises InterviewTurn: With the step that follows the cart, after a checkout.
        """
        ...

    def record_step(self) -> None:
        """Save the step that Smarter's reply shows, once the reply is in the thread, with its message id."""
        ...

    def save_run(self) -> None:
        """Queue the save of the session's run, when the prompt ends, if the prompt started or changed it."""
        ...


class InterviewsMixin(ConfirmationsMixin):
    """
    Give the harness the Interview of the prompt's LLMClient.

    See the module's docstring.
    """

    @cached_property
    def interview(self) -> PromptInterview:
        """
        The Interview of the prompt's LLMClient, which is loaded when the prompt first consults it.

        :returns: The Interview.
        """
        load_interview: Callable[[InterviewsMixin], PromptInterview] = import_string(INTERVIEW_LOADER)
        interview = load_interview(self)
        return interview

    @property
    def interview_progress(self) -> Optional[PromptChatApiInterviewProgress]:
        """
        How far the person is through the Interview, for the prompt's response.

        :returns: The progress, or None when the prompt isn't part of an Interview.
        """
        return self.interview.progress

    def personalization_paused(self) -> bool:
        """
        Whether the visitor's profile is left out of the prompt: while the LLMClient's Interview waits or is under way.

        :returns: True if the LLMClient has an Interview whose run in this session isn't over.
        """
        return self.interview.personalization_paused()


__all__ = ["INTERVIEW_LOADER", "InterviewTurn", "InterviewsMixin", "PromptInterview"]
