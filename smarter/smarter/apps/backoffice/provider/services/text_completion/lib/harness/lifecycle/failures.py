"""
Answer a prompt that failed: with the provider's error, or Smarter's.

:meth:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.SmarterHarness.harness` catches every exception that a prompt raises, other than those that end it early on purpose, and
hands it to :meth:`PromptFailuresMixin.handle_prompt_exception`. An error of the LLM provider, as its api describes it
(:meth:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.api.ProviderApi.rejection_of`), keeps the provider's status and message, so that the person sees what the
provider said, e.g. a 400 for a model that doesn't exist or a 429 for a rate limit. Any other exception is Smarter's
own, a bug, and is always logged.

Either way, :meth:`PromptFailuresMixin.handle_prompt_failure` answers the prompt with the error, keeps it in the thread,
where the workbench displays it, and sends the ``chat_response_failure`` signal with the stack trace.
"""

import traceback

from smarter.apps.backoffice.prompt.signals import chat_response_failure
from smarter.apps.backoffice.provider.services.text_completion.lib.exception_map import (
    exception_status_and_message,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.const import (
    should_log,
)
from smarter.lib import logging

from .llm_requests import LLMRequestsMixin

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)


class PromptFailuresMixin(LLMRequestsMixin):
    """Answer a prompt that raised an exception with an error response: the provider's, or Smarter's."""

    def handle_prompt_failure(self, e: Exception, error_message: str, client_error: bool = False) -> None:
        """
        Answer a prompt that failed with an error response, and send the ``chat_response_failure`` signal.

        Called from :meth:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.SmarterHarness.harness`'s ``except`` blocks, so that the signal carries the stack trace.
        An error is kept in the message history, so that the prompt engineer's workbench can display it.

        :param e: The exception that the prompt raised.
        :param error_message: The error's message, for the response: the LLM provider's own, or Smarter's.
        :param client_error: Whether the failure is the request's error, e.g. the LLM provider's 4xx,
            which the signal's receiver logs as one warning, without the stack trace.
        """
        stack_trace = traceback.format_exc()
        chat_response_failure.send(
            sender=self.harness,
            iteration=self.iteration,
            prompt=self.prompt,
            request_meta_data=self.request_meta_data,
            exception=e,
            first_iteration=self.first_iteration,
            second_iteration=self.second_iteration,
            messages=self.messages,
            stack_trace=stack_trace,
            client_error=client_error,
        )
        self.first_response = self.local_completion("error_response", error_message, "stop")
        self.handle_response()
        self.append_openai_error_response(self.first_response, e)

    def handle_prompt_exception(self, e: Exception) -> tuple[int, str]:
        """
        Answer a prompt that raised an exception, with the error's status and message.

        An error of the LLM provider, as its api describes it (:meth:`~.base.api.ProviderApi.rejection_of`), keeps the
        provider's own status and message, so that the client sees what the provider said. A 4xx, e.g. a model that
        doesn't exist, is the request's error, not Smarter's. Any other exception is Smarter's own error, a bug, and is
        logged whatever the prompt logging switch says.

        :param e: The exception.
        :returns: The HTTP status and the error message that the client gets.
        """
        rejection = self.provider_api.rejection_of(e)
        if rejection is not None:
            self.handle_prompt_failure(e, rejection.message, client_error=rejection.is_client_error)
            return rejection.status_code, rejection.message
        error_status, error_message = exception_status_and_message(e)
        # the message is the one the client gets, not the exception, which may hold the request's data.
        prompt_id = getattr(self.prompt, "pk", None)
        base_logger.error(
            "prompt %s raised an unexpected %s: %s",
            prompt_id,
            type(e).__name__,
            error_message or "unknown",
        )
        self.handle_prompt_failure(e, error_message)
        return error_status, error_message


__all__ = ["PromptFailuresMixin"]
