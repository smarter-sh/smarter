"""
Include a user's attached files in the messages and requests that a harness sends to the LLM.

The chat uploads files before the message is sent, and the prompt's request references them by token in
``smarter_attachments``. The harness loads the files and adds them to the user's message: the text of each document, and
a link to each image (:mod:`smarter.apps.backoffice.llmtool.attachments`). The input Guardrails therefore screen the
text of documents together with the message, but not the contents of images.

Immediately before each request is sent, :meth:`AttachmentsMixin.with_attached_images` replaces the links with the image
data. If the model does not accept images and rejects the request, :meth:`AttachmentsMixin.retry_without_images` has it
sent again with a text in place of each image, which instructs the LLM to inform the user.
"""

from collections.abc import Sequence
from http import HTTPStatus

from smarter.apps.backoffice.harness.signals import (
    RETRY_WITHOUT_IMAGES,
    llm_request_retried,
)
from smarter.apps.backoffice.harness.utils import (
    get_request_body,
)
from smarter.apps.backoffice.llmtool.attachments.exceptions import AttachmentError
from smarter.apps.backoffice.llmtool.attachments.service import (
    attachments_to_send,
    message_parts,
)
from smarter.apps.backoffice.llmtool.attachments.view import (
    has_images,
    with_image_data,
    without_images,
)
from smarter.apps.backoffice.prompt.models import Prompt, PromptMedia
from smarter.apps.backoffice.prompt.turns import current_source
from smarter.apps.backoffice.provider.services.text_completion.apis.base import (
    ProviderRejection,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    attachments_of,
    with_attachments,
    with_source,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.openai.messages import user_message
from smarter.lib.typing import SmarterDictType

from .const import should_log
from .state import ProviderState

base_logger = logging.getSmarterLogger(__name__)
logger = logging.WaffleSwitchedLoggerWrapper(base_logger, should_log)

REJECTIONS_OF_IMAGES = (
    HTTPStatus.BAD_REQUEST.value,
    HTTPStatus.NOT_FOUND.value,
    HTTPStatus.UNSUPPORTED_MEDIA_TYPE.value,
    HTTPStatus.UNPROCESSABLE_ENTITY.value,
    HTTPStatus.INTERNAL_SERVER_ERROR.value,
)
"""The HTTP statuses with which providers reject a request that contains images.

Status 500 is included because some self-hosted servers return it in this case.
"""

IMAGE_WORDS = ("image", "vision", "multimodal", "multi-modal")
"""Lowercase keywords that identify a provider's error message as a rejection of images.

A message that contains at least one of them is treated as such a rejection.
"""


class AttachmentsMixin(ProviderState):
    """
    Adds attached files to the user's message, and image data to the requests that are sent to the LLM.

    The harness calls :meth:`requested_attachments` before it builds the thread, and :meth:`with_attached_images`
    immediately before each request. An image is stored in the thread as a link and never as data, so that the saved
    conversation remains small.
    """

    attachments: Sequence[PromptMedia] = ()
    """The files attached to the current prompt's message."""

    images_rejected: bool = False
    """Whether the model has rejected an image during this prompt.

    If so, all further requests of the prompt are sent without images.
    """

    def requested_attachments(self) -> list[PromptMedia]:
        """
        Load the files that the request references in ``smarter_attachments``.

        :returns: The files' rows, or an empty list if the request references none.
        :raises SmarterValueError: If attachments are not enabled for the LLMClient, the list is malformed, or a file is
            not ready.
        """
        if not self.data:
            return []
        request_body = get_request_body(data=self.data)
        tokens = request_body.get(_InternalKeys.SMARTER_ATTACHMENTS_KEY)
        if not tokens:
            return []
        if not isinstance(tokens, list) or not all(isinstance(token, str) for token in tokens):
            raise SmarterValueError(f"The request's {_InternalKeys.SMARTER_ATTACHMENTS_KEY} must be a list of tokens.")
        prompt = self.prompt
        if not isinstance(prompt, Prompt) or prompt.llmclient is None:
            return []
        settings = prompt.llmclient.media_settings()
        if settings is None or settings.attachments is None:
            raise SmarterValueError("This LLMClient takes no files.")
        try:
            files = attachments_to_send(prompt.pk, tokens)
        except AttachmentError as e:
            raise SmarterValueError(str(e)) from e
        return files

    def person_message(self, text: str, thread: Sequence[SmarterThreadMessage] = ()) -> SmarterThreadMessage:
        """
        Create the user's message, including any attached files and, for a platform prompt, its source.

        :param text: The text of the message.
        :param thread: The conversation so far. The numbering of the new files continues from the files that it
            contains.
        :returns: The message. Its content is a string, or a list of content parts if files are attached.
        """
        if not self.attachments:
            source = current_source()
            if source:
                return with_source(user_message(text), source)
            return user_message(text)
        earlier = 0
        for message in thread:
            earlier += len(attachments_of(message))
        content, shown = message_parts(text, self.attachments, first_number=earlier + 1)
        files = [attachment.model_dump(mode="json", exclude_none=True) for attachment in shown]
        return with_attachments(user_message(content), files)

    def with_attached_images(self, completions_kwargs: SmarterDictType) -> SmarterDictType:
        """
        Return a request in which each link to an attached image is replaced with the image's data.

        If the model has already rejected images during this prompt, each image is replaced with a text instead.

        :param completions_kwargs: The request.
        :returns: A modified copy, or the original request if it contains no images.
        """
        messages = completions_kwargs.get(_InternalKeys.MESSAGES_KEY) or []
        if not has_images(messages):
            return completions_kwargs
        copy = dict(completions_kwargs)
        if self.images_rejected:
            copy[_InternalKeys.MESSAGES_KEY] = without_images(messages)
            return copy
        copy[_InternalKeys.MESSAGES_KEY] = with_image_data(messages)
        return copy

    def retry_without_images(self, rejection: ProviderRejection, completions_kwargs: SmarterDictType) -> bool:
        """
        Determine whether a rejected request should be sent again without its images.

        If so, :attr:`images_rejected` is set, which causes :meth:`with_attached_images` to omit the images, and the
        ``llm_request_retried`` signal is sent. The caller is responsible for sending the request again.

        :param rejection: The provider's rejection.
        :param completions_kwargs: The rejected request.
        :returns: True if the provider rejected the request because of its images, and they have not been omitted
            already.
        """
        if self.images_rejected or rejection.status_code not in REJECTIONS_OF_IMAGES:
            return False
        if not has_images(completions_kwargs.get(_InternalKeys.MESSAGES_KEY) or []):
            return False
        message = rejection.message.lower()
        if not any(word in message for word in IMAGE_WORDS):
            return False
        self.images_rejected = True
        base_logger.warning("model %s rejected a request's images. Sending it without them.", self.model)
        llm_request_retried.send(
            sender=self.retry_without_images,
            provider_name=self.provider_name,
            model=str(self.model),
            parameter=_InternalKeys.MESSAGES_KEY,
            retry=RETRY_WITHOUT_IMAGES,
        )
        return True


__all__ = ["AttachmentsMixin"]
