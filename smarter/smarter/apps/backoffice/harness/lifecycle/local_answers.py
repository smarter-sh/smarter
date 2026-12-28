"""
The answers that Smarter writes itself, without the LLM, and the prompt's final response.

Some prompts are answered without the LLM, or after it failed: a cached answer to a conversation's first message,
the LLMClient's Interview's next step, a message that an input guardrail blocked, a used-up budget, or an error.
:meth:`LocalAnswersMixin.local_completion` writes such an answer as a ``ChatCompletion``, the same type as the LLM's,
which uses no tokens, so that every prompt's response has one shape. :meth:`LocalAnswersMixin.answer_without_llm`
makes it the prompt's final response, and :meth:`LocalAnswersMixin.final_response` returns that response, whoever
wrote it: the first request's, or the last tool round's.
"""

import time
from typing import Literal, Optional

from openai.types.chat.chat_completion import ChatCompletion, Choice
from openai.types.completion_usage import CompletionUsage

from smarter.apps.backoffice.harness.signals import prompt_answered_locally
from smarter.lib.openai.messages import reply_message

from .prepare import PreparePromptMixin


class LocalAnswersMixin(PreparePromptMixin):
    """
    The step that writes the answers that the LLM doesn't, and returns the prompt's final response.

    Smarter's own answers have the type of the LLM's, ``ChatCompletion``, so the rest of the lifecycle treats them
    alike. For example, this is how the harness answers a prompt whose budget is used up:

    .. code-block:: python

        response = self.local_completion("budget_exceeded", exceeded.message, "stop")
        self.answer_without_llm(response, ANSWERED_BY_BUDGET)
    """

    def final_response(self) -> Optional[ChatCompletion]:
        """
        Return the prompt's last response: the first, or the last tool round's.

        :returns: The response, or None if there is none.
        """
        if self.iteration >= 2:
            return self.second_response
        return self.first_response

    def local_completion(
        self, response_id: str, content: str, finish_reason: Literal["stop", "content_filter"]
    ) -> ChatCompletion:
        """
        Return a response that Smarter writes itself, when the LLM is not called or failed.

        It uses no tokens, and its ``system_fingerprint`` is its id and the time it was written.

        :param response_id: The response's id, e.g. ``guardrail_blocked``, ``budget_exceeded`` or
            ``error_response``.
        :param content: The assistant's message, e.g. the guardrail's or the error's.
        :param finish_reason: ``content_filter`` for a guardrail's block, ``stop`` otherwise.
        :returns: The response.
        """
        created_time = int(time.time())
        message = reply_message(content)
        choice = Choice(message=message, finish_reason=finish_reason, index=0)
        usage = CompletionUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0)
        completion = ChatCompletion(
            id=response_id,
            model=self.model or "unknown",
            choices=[choice],
            usage=usage,
            system_fingerprint=f"{response_id}_{created_time}",
            created=created_time,
            object="chat.completion",
        )
        return completion

    def answer_without_llm(self, response: ChatCompletion, answered_by: str) -> None:
        """
        Answer the prompt with a response that the LLM didn't write, and send the ``prompt_answered_locally`` signal.

        The response is a cached one, an Interview's, a guardrail's or a budget's.

        It is the prompt's final response. After rounds of tool calls, e.g. when the LLM checked out an Interview's
        cart, it replaces the last round's response, which
        :meth:`~smarter.apps.backoffice.harness.base.request_response.completion.RequestResponseMixin.handle_completion`
        would otherwise return: the LLM's tool calls, with no text.

        :param response: The response.
        :param answered_by: What wrote it, one of the signal's ``ANSWERED_BY_*`` constants.
        """
        prompt_answered_locally.send(sender=self.answer_without_llm, prompt=self.prompt, answered_by=answered_by)
        tool_rounds_ran = self.iteration >= 2
        if tool_rounds_ran:
            self.second_response = response
        else:
            self.iteration = 1
            self.first_response = response
        self.handle_response()
        self.append_openai_response(response)


__all__ = ["LocalAnswersMixin"]
