"""
The attachment api: the files that a person attaches to a message in Smarter Chat.

The chat uploads each file here as soon as the person picks, pastes or drops it. A worker prepares it for the LLM, and the
chat asks here until it is ready, which it must be before the message is sent. The LLMClient's manifest turns it on with
``spec.config.media.attachments``. See :mod:`smarter.apps.backoffice.llmtool.attachments`.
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
"""The field of the upload's form that has the file."""


class PromptAttachmentView(PromptFeedbackView):
    """
    The attachment api: ``/attachments/`` on a deployed LLMClient's host, and.

    ``/api/v1/llm-clients/<hashed_id>/attachments/``.

    It continues the chat session of the request's user as :class:`PromptFeedbackView` does, and never starts one. A form
    uploads a file; its ``session_key`` is a query parameter. A JSON body asks which files are ready, or deletes one that the person
    removed. The journal records an upload, without the file, and a removal. It doesn't record the chat's questions,
    which it repeats every second or so.
    """

    @property
    def is_forget_request(self) -> bool:
        """An attachment is never a request to forget the visitor."""
        return False

    def config_response(  # type: ignore[override]
        self, request: HttpRequest
    ) -> Union[SmarterJournaledJsonResponse, SmarterJournaledJsonErrorResponse, JsonResponse]:
        """
        Take a file, say which files are ready, or delete one.

        :param request: The request: a form with the file, or a JSON body that is a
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
        Return a journaled response with files.

        :param request: The request.
        :param attachments: The files.
        :returns: The response.
        """
        result = PromptChatApiSmarterAttachments(smarter_attachments=attachments)
        data = {"data": result.model_dump(mode="json")}
        return SmarterJournaledJsonResponse(request=request, data=data, thing=self.thing, command=self.command)

    def upload_response(self, request: HttpRequest, maximum: int) -> SmarterJournaledJsonResponse:
        """
        Take a file, which a worker then prepares.

        :param request: The request, whose form has the file.
        :param maximum: How many files the LLMClient accepts in a conversation.
        :returns: The file, which is being processed.
        :raises AttachmentError: If the file is refused.
        """
        prompt = required(required(self.session, "session").prompt, "prompt")
        attachment = upload_attachment(prompt.pk, request.FILES.get(FILE_FIELD), maximum)
        return self.journaled_files(request, [attachment])

    def files_response(
        self, request: HttpRequest
    ) -> Union[SmarterJournaledJsonResponse, SmarterJournaledJsonErrorResponse, JsonResponse]:
        """
        Say which files are ready, or delete the one that the person removed.

        :param request: The request.
        :returns: The files that the chat asked about, none for a removal, or an error response.
        :raises AttachmentError: If the file to delete was already sent.
        """
        try:
            body = PromptChatApiAttachmentRequest.model_validate(self.data)
        except ValidationError as e:
            # the fields that are wrong, without their values.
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
