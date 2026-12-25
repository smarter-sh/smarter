"""
The attachment API, with which Smarter Chat uploads the files that a user attaches to a message.

The chat uploads each file as soon as the user picks, pastes or drops it. A worker prepares the file for the LLM, and
the chat polls this API until the file is ready, which it must be before the message can be sent. The API is enabled by
``spec.config.media.attachments`` in the LLMClient's manifest. See :mod:`smarter.apps.backoffice.llmtool.attachments`.
"""

from typing import Union

from django.http import HttpRequest, JsonResponse
from pydantic import ValidationError

from smarter.apps.backoffice.llmtool.attachments.exceptions import AttachmentError
from smarter.apps.backoffice.llmtool.attachments.service import (
    attachment_statuses,
    remove_attachment,
    upload_attachment,
)
from smarter.apps.backoffice.prompt.contract.builders import (
    PromptChatApiBadRequestError,
    PromptChatApiForbiddenError,
)
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiAttachment,
    PromptChatApiAttachmentRequest,
    PromptChatApiSmarterAttachments,
)
from smarter.apps.core.journal.context import journal_context
from smarter.apps.core.journal.http import (
    SmarterJournaledJsonErrorResponse,
    SmarterJournaledJsonResponse,
)
from smarter.common.api import SmarterApiVersions
from smarter.lib.typing import required

from .prompt_feedback_view import PromptFeedbackView

FILE_FIELD = "file"
"""The name of the form field that contains the uploaded file."""


class PromptAttachmentView(PromptFeedbackView):
    """
    The view of the attachment API, which uploads files, reports their status, and deletes them.

    It is served at ``/attachments/`` on a deployed LLMClient's host, and at
    ``/api/v1/llm-clients/<hashed_id>/attachments/``.

    Like :class:`PromptFeedbackView`, it requires an existing chat session that belongs to the request's user, and never
    creates one. A ``multipart/form-data`` request uploads a file, and passes the ``session_key`` as a query parameter.
    A JSON request either returns the status of files, or deletes a file that the user removed from the message.

    Uploads, without the file's contents, and deletions are recorded in the journal. Status requests are not, because
    the chat repeats them about once per second.
    """

    @property
    def is_forget_request(self) -> bool:
        """Always False, because this API does not handle requests to forget a visitor."""
        return False

    def config_response(  # type: ignore[override]
        self, request: HttpRequest
    ) -> Union[SmarterJournaledJsonResponse, SmarterJournaledJsonErrorResponse, JsonResponse]:
        """
        Upload a file, return the status of files, or delete a file.

        :param request: The request, which contains either a form with the file, or a JSON body that conforms to
            :class:`~smarter.apps.backoffice.prompt.contract.models.PromptChatApiAttachmentRequest`.
        :returns: ``{"data": {"smarter_attachments": [<the files>]}}``, or an error response.
        """
        llmclient = required(self.llmclient, "llmclient")
        with journal_context(llmclient.record_locator):
            media = llmclient.media_settings()
            if media is None or media.attachments is None:
                return self.error_response(request, PromptChatApiForbiddenError("This LLMClient takes no files."))
            try:
                if request.content_type == "multipart/form-data":
                    return self.upload_response(request, media.attachments.maxPerConversation)
                return self.files_response(request)
            except AttachmentError as e:
                return self.error_response(request, PromptChatApiBadRequestError(str(e)))

    def journaled_files(
        self, request: HttpRequest, attachments: list[PromptChatApiAttachment]
    ) -> SmarterJournaledJsonResponse:
        """
        Create a response that contains files, and that is recorded in the journal.

        :param request: The request.
        :param attachments: The files.
        :returns: The response.
        """
        result = PromptChatApiSmarterAttachments(smarter_attachments=attachments)
        data = {"data": result.model_dump(mode="json")}
        return SmarterJournaledJsonResponse(request=request, data=data, thing=self.thing, command=self.command)

    def upload_response(self, request: HttpRequest, maximum: int) -> SmarterJournaledJsonResponse:
        """
        Upload a file, and queue its preparation.

        :param request: The request, whose form contains the file in the field :data:`FILE_FIELD`.
        :param maximum: The maximum number of files that the LLMClient accepts per conversation.
        :returns: A response that contains the file, with the status ``processing``.
        :raises AttachmentError: If the file is rejected.
        """
        prompt = required(required(self.session, "session").prompt, "prompt")
        attachment = upload_attachment(prompt.pk, request.FILES.get(FILE_FIELD), maximum)
        return self.journaled_files(request, [attachment])

    def files_response(
        self, request: HttpRequest
    ) -> Union[SmarterJournaledJsonResponse, SmarterJournaledJsonErrorResponse, JsonResponse]:
        """
        Return the status of the requested files, or delete a file that the user removed.

        :param request: The request.
        :returns: A response that contains the requested files, or no files after a deletion, or an error response if
            the request body is invalid.
        :raises AttachmentError: If the file to delete has already been sent.
        """
        try:
            body = PromptChatApiAttachmentRequest.model_validate(self.data)
        except ValidationError as e:
            # report only the names of the invalid fields, not their values.
            fields = sorted({".".join(str(part) for part in error["loc"]) or "body" for error in e.errors()})
            message = f"The request is invalid. Check: {', '.join(fields)}."
            return self.error_response(request, PromptChatApiBadRequestError(message))
        session = required(self.session, "session")
        prompt = required(session.prompt, "prompt")
        if body.smarter_remove_attachment is not None:
            chat_helper = required(session.chat_helper, "chat_helper")
            remove_attachment(prompt.pk, body.smarter_remove_attachment, chat_helper.prompt_history or [])
            return self.journaled_files(request, [])
        attachments = attachment_statuses(prompt.pk, body.smarter_attachments)
        result = PromptChatApiSmarterAttachments(smarter_attachments=attachments)
        data = {"data": result.model_dump(mode="json"), "api": SmarterApiVersions.V1, "metadata": {}}
        return JsonResponse(data)


__all__ = ["PromptAttachmentView"]
