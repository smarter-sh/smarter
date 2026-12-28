"""
Finish a prompt: save what it changed, announce it, and return its response.

:meth:`FinishPromptMixin.finish_prompt` is the last thing that
:meth:`~smarter.apps.backoffice.harness.harness.SmarterHarness.harness` does, whether the prompt succeeded or failed. It
formats the final response as the chat api's, saves the thread's changes and the Interview's, sends the
``prompt_finished`` signal, and returns the response: the answer with status 200, or the error with its own status, with
the answer beside it.
"""

from http import HTTPStatus
from typing import Optional

from smarter.apps.backoffice.harness.protocols import (
    SmarterChatCompletionResponseType,
)
from smarter.apps.backoffice.harness.signals import prompt_finished
from smarter.apps.backoffice.harness.utils import (
    http_response_factory,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.common.exceptions import SmarterValueError

from .failures import PromptFailuresMixin


class FinishPromptMixin(PromptFailuresMixin):
    """
    The last step of a prompt: save its changes, send ``prompt_finished``, and return the chat api's response.

    It builds on every other step, so :class:`~smarter.apps.backoffice.harness.harness.SmarterHarness` inherits from it
    alone.
    """

    def finish_prompt(
        self, error_status: Optional[int], error_message: Optional[str]
    ) -> SmarterChatCompletionResponseType:
        """
        Format the prompt's response, and send the ``prompt_finished`` signal.

        :param error_status: The HTTP status of the prompt's error, if it failed.
        :param error_message: The prompt's error message, if it failed.
        :returns: The HTTP response: the LLM's answer, or the error, with its own status, and the
            answer.
        :raises SmarterValueError: If the response is not a dictionary.
        """
        completion = self.handle_completion()
        # a message that a step changed in place, after the last message was added, is saved now.
        self.save_thread_changes(self.messages)
        # the Interview run that the prompt started or changed, e.g. its step, cart or record, is queued once, now.
        self.interview.save_run()

        prompt_finished.send(
            sender=self.harness,
            prompt=self.prompt,
            request=self.first_iteration.get(_InternalKeys.REQUEST_KEY),
            response=completion,
            messages=self.messages,
        )
        if error_status is not None and error_status != HTTPStatus.OK.value:
            retval = http_response_factory(
                status=error_status,
                body={"error": {"status": error_status, "message": error_message}, "response": completion},
            )
        else:
            retval = http_response_factory(status=HTTPStatus.OK, body=completion)
        if not isinstance(retval, dict):
            raise SmarterValueError(
                f"{self.formatted_class_name}: http_response_factory() should have returned a dictionary, but instead returned {type(retval)}"
            )
        return retval


__all__ = ["FinishPromptMixin"]
