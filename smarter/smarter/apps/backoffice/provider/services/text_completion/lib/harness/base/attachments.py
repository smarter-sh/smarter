"""
The files that a person attaches to a prompt's message.

The chat uploads each file before the message is sent, and the prompt's request names them, in ``smarter_attachments``. The
harness reads them, and writes them into the person's message: the text of each document, and a link to each image
(:mod:`smarter.apps.backoffice.llmtool.attachments`). The input Guardrails then screen the documents' text with the message,
though not what an image shows.

Just before each request is sent, :meth:`AttachmentsMixin.with_attached_images` replaces the links with the images. A
model that can't read images rejects them, and gets a text in their place that asks it to tell the person
(:meth:`AttachmentsMixin.retry_without_images`).
"""

from collections.abc import Sequence
from http import HTTPStatus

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
from smarter.apps.backoffice.provider.services.text_completion.lib.internal_keys import (
    _InternalKeys,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    attachments_of,
    with_attachments,
    with_source,
)
from smarter.apps.backoffice.provider.services.text_completion.utils import (
    get_request_body,
)
from smarter.apps.backoffice.provider.signals import (
    RETRY_WITHOUT_IMAGES,
    llm_request_retried,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.openai.messages import user_message
from smarter.lib.typing import SmarterDictType

from .api import ProviderRejection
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
"""The statuses with which providers reject a request's images.

Some self-hosted servers answer with a 500.
"""

IMAGE_WORDS = ("image", "vision", "multimodal", "multi-modal")
"""The words of which such a rejection's message has one, in lower case."""


class AttachmentsMixin(ProviderState):
    """Write the person's files into their message, and send their images to a model that reads them."""

    attachments: Sequence[PromptMedia] = ()
    """The files that the current prompt sends."""

    images_rejected: bool = False
    """Whether the prompt's model rejected an image, so that its later requests are sent without them."""

    def requested_attachments(self) -> list[PromptMedia]:
        """
        Return the files that the request names, in its ``smarter_attachments``.

        :returns: Their rows, or an empty list.
        :raises SmarterValueError: If the LLMClient takes no files, the list is malformed, or a file isn't ready.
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
        Return the person's message, with the files that they attached.

        :param text: What they wrote.
        :param thread: The conversation so far, whose files are numbered first.
        :returns: The message: a text, or, with files, a list of parts.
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
        Return a request with its images, in place of Smarter's links to them.

        :param completions_kwargs: The request.
        :returns: A copy with the images, or the request itself if it shows none.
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
        Send a request without its images again, if its model rejected them.

        :param rejection: The provider's rejection.
        :param completions_kwargs: The rejected request.
        :returns: Whether the request may be sent again.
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
