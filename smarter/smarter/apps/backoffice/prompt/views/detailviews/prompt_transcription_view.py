"""
The transcription api: a recording of what a person said into Smarter Chat's microphone, turned into text.

The chat shows a microphone when the LLMClient's manifest has ``spec.config.media.transcription``. It records the
person, posts the recording here, and puts the text in the message box, for the person to read, change and send. See
:mod:`smarter.apps.backoffice.llmtool.media.transcription`.
"""

from http import HTTPStatus
from typing import Union

from django.http import HttpRequest
from pydantic import ValidationError

from smarter.apps.backoffice.llmtool.media.transcription import (
    TranscriptionError,
    recording_of,
    transcribe_recording,
)
from smarter.apps.backoffice.prompt.contract.builders import (
    PromptChatApiBadRequestError,
    PromptChatApiError,
    PromptChatApiForbiddenError,
    PromptChatApiLLMProviderError,
)
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiSmarterTranscript,
    PromptChatApiTranscript,
    PromptChatApiTranscriptionRequest,
)
from smarter.apps.core.account.models.budget import SmarterBudgetExceededError
from smarter.apps.core.journal.context import journal_context
from smarter.apps.core.journal.http import (
    SmarterJournaledJsonErrorResponse,
    SmarterJournaledJsonResponse,
)
from smarter.lib.typing import required

from .prompt_feedback_view import PromptFeedbackView


def chat_api_error(error: TranscriptionError) -> PromptChatApiError:
    """
    Return the chat api's error for a recording that couldn't be transcribed.

    :param error: The error, with its http status.
    :returns: The chat api's error, with the same message and status.
    """
    message = str(error)
    if error.status == HTTPStatus.FORBIDDEN.value:
        return PromptChatApiForbiddenError(message)
    if error.status == HTTPStatus.BAD_REQUEST.value:
        return PromptChatApiBadRequestError(message)
    provider_error = PromptChatApiLLMProviderError(message)
    provider_error.status = error.status
    return provider_error


class PromptTranscriptionView(PromptFeedbackView):
    """
    The transcription api of a chat's microphone.

    Its urls are ``/transcription/`` on a deployed LLMClient's host, and
    ``/api/v1/llm-clients/<hashed_id>/transcription/``.

    It continues the chat session of the request's user as :class:`PromptFeedbackView` does, and never starts one: the
    microphone is in a chat that has its configuration already. The journal records the request and its text under the
    LLMClient, as it records a prompt (a recording larger than the journal keeps, only by its size), and the call to the
    Provider as the LLMClient's own.
    """

    @property
    def is_forget_request(self) -> bool:
        """
        Return whether the request asks to forget the visitor, which a transcription never does.

        :returns: False.
        """
        return False

    def config_response(
        self, request: HttpRequest
    ) -> Union[SmarterJournaledJsonResponse, SmarterJournaledJsonErrorResponse]:
        """
        Turn the person's recording into text.

        :param request: The request, whose body is a
            :class:`~smarter.apps.backoffice.prompt.contract.models.PromptChatApiTranscriptionRequest`.
        :returns: ``{"data": {"smarter_transcription": {"text": <the text>}}}``, or an error response.
        """
        llmclient = required(self.llmclient, "llmclient")
        with journal_context(llmclient.record_locator):
            try:
                body = PromptChatApiTranscriptionRequest.model_validate(self.data)
            except ValidationError as e:
                # the fields that are wrong, without their values.
                fields = sorted({".".join(str(part) for part in error["loc"]) or "body" for error in e.errors()})
                message = f"The recording is invalid. Check: {', '.join(fields)}."
                return self.error_response(request, PromptChatApiBadRequestError(message))
            recording = body.smarter_transcription
            try:
                content = recording_of(recording.data)
                transcript = transcribe_recording(llmclient, content, recording.format)
            except TranscriptionError as e:
                return self.error_response(request, chat_api_error(e))
            except SmarterBudgetExceededError:
                error = PromptChatApiForbiddenError("This LLMClient's budget is used up.")
                return self.error_response(request, error)
            result = PromptChatApiSmarterTranscript(smarter_transcription=PromptChatApiTranscript(text=transcript.text))
            data = {"data": result.model_dump(mode="json")}
            return SmarterJournaledJsonResponse(request=request, data=data, thing=self.thing, command=self.command)


__all__ = ["PromptTranscriptionView", "chat_api_error"]
