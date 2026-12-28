"""
The tool with which the LLM reopens a file that the user attached earlier in the conversation.

The LLM receives a file when it is sent, but may not retain access to all of it: the images of older messages are
replaced with a note, compaction summarizes older messages, and only the first part of a long document is sent. The
tool, ``smarter_attachment_open``, retrieves a file by its number within the conversation. It returns a part of a
document's text, or the links to the file's images, which are then included in the message that follows the tool's
result (:func:`~smarter.apps.backoffice.llmtool.attachments.view.with_opened_images`).
"""

from collections.abc import Sequence
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from smarter.apps.backoffice.llmtool.toolkit import ToolCallAnswer, ToolWait
from smarter.apps.backoffice.prompt.models.prompt_media import PromptMedia
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    attachments_of,
)
from smarter.lib.openai.tools import arguments_of, function_tool, validation_errors
from smarter.lib.typing import SmarterDictType

from .const import OPEN_ATTACHMENT
from .service import document_part, document_parts, image_urls_of
from .view import OpenedAttachment

DESCRIPTION = (
    "Opens a file that the person attached earlier in this conversation, by its number, when you need to see it again: "
    "an image that is no longer shown, or a part of a document's text."
)
"""The description of the tool that is sent to the LLM."""

OPENED = "opened"
"""The status of an attachment that was opened."""

INVALID = "invalid"
"""The status of a call whose arguments are not valid."""

SHOWN_TEXT = "The next message shows it."
"""The message that the tool returns when it opens images.

A tool's result cannot contain images, because providers accept them only in user messages.
"""


class OpenAttachmentArguments(BaseModel):
    """The arguments of :data:`~.const.OPEN_ATTACHMENT`."""

    model_config = ConfigDict(extra="forbid")

    attachment: int = Field(ge=1, description="The attachment's number, as its message gives it.")
    part: int = Field(default=1, ge=1, description="Which part of a long document to read, counting from 1.")


def attached_tokens(messages: Sequence[SmarterThreadMessage]) -> dict[int, str]:
    """
    Return the tokens of all of the files attached to a conversation.

    :param messages: The conversation's messages.
    :returns: The tokens, keyed by the file's number within the conversation.
    """
    tokens = {}
    for message in messages:
        for attachment in attachments_of(message):
            number = attachment.get("number")
            token = attachment.get("token")
            if isinstance(number, int) and isinstance(token, str):
                tokens[number] = token
    return tokens


class AttachmentToolkit:
    """
    The toolkit that provides the ``smarter_attachment_open`` tool.

    It implements the :class:`~smarter.apps.backoffice.llmtool.toolkit.Toolkit` protocol.

    :param prompt_id: The id of the chat session's Prompt.
    :param tokens: The tokens of the conversation's files, keyed by the file's number.
    """

    def __init__(self, prompt_id: int, tokens: dict[int, str]):
        self.prompt_id = prompt_id
        self.tokens = tokens

    @property
    def tools(self) -> list[SmarterDictType]:
        """
        Return the tool's definition, in the format of the OpenAI API.

        :returns: A list that contains the one tool.
        """
        return [function_tool(OPEN_ATTACHMENT, DESCRIPTION, OpenAttachmentArguments)]

    def owns(self, function_name: str) -> bool:
        """
        Return whether a function belongs to this toolkit.

        :param function_name: The name of the function that the LLM called.
        :returns: True if the function is :data:`~.const.OPEN_ATTACHMENT`.
        """
        return function_name == OPEN_ATTACHMENT

    def display_name(self, function_name: str) -> str:
        """
        Return the tool's display name, which is the same as its function name.

        :param function_name: The name of the function that the LLM called.
        :returns: The function's name.
        """
        return function_name

    def resource_name(self, function_name: str) -> Optional[str]:
        """
        Return None, because the tool is built in and is not provided by a resource.

        :param function_name: The name of the function that the LLM called.
        :returns: None.
        """
        return None

    def waits_for(self, function_name: str, arguments: Optional[SmarterDictType] = None) -> ToolWait:
        """
        Return the approval that a call requires, which is none: the user attached the file for the LLM to read.

        :param function_name: The name of the function that the LLM called.
        :param arguments: The call's arguments, or None if they are not yet known.
        :returns: :attr:`~smarter.apps.backoffice.llmtool.toolkit.ToolWait.NONE`.
        """
        return ToolWait.NONE

    def budget_resource(self, function_name: str) -> Optional[str]:
        """
        Return None, because opening a file incurs no charge of its own.

        :param function_name: The name of the function that the LLM called.
        :returns: None.
        """
        return None

    def cacheable(self, function_name: str, result: ToolCallAnswer) -> bool:
        """
        Return False, because the file is private to one user's conversation.

        :param function_name: The name of the function that the LLM called.
        :param result: The call's result.
        :returns: False.
        """
        return False

    def answer(self, function_name: str, arguments: SmarterDictType) -> ToolCallAnswer:
        """
        Execute a call to the tool.

        :param function_name: The name of the function that the LLM called.
        :param arguments: The call's arguments.
        :returns: The result, whose output is an
            :class:`~smarter.apps.backoffice.llmtool.attachments.view.OpenedAttachment` serialized to JSON.
        """
        opened = self.open(arguments)
        output: JsonValue = opened.model_dump(mode="json", exclude_defaults=True)
        return ToolCallAnswer(output=output)

    def open(self, arguments: SmarterDictType) -> OpenedAttachment:
        """
        Retrieve a file's images, or the requested part of its text.

        :param arguments: The call's arguments, which are validated as :class:`OpenAttachmentArguments`.
        :returns: The opened file, or, if the call is invalid, a result whose status is ``invalid`` and whose message
            describes the error to the LLM.
        """
        try:
            request = OpenAttachmentArguments.model_validate(arguments_of(arguments))
        except ValidationError as e:
            return OpenedAttachment(status=INVALID, message="; ".join(validation_errors(e)))
        except ValueError as e:
            return OpenedAttachment(status=INVALID, message=str(e))
        row = None
        token = self.tokens.get(request.attachment)
        if token is not None:
            row = PromptMedia.objects.filter(prompt_id=self.prompt_id, token=token).first()
        if row is None:
            return OpenedAttachment(
                status=INVALID, message=f"This conversation has no attachment {request.attachment}."
            )
        images = image_urls_of(row)
        if images:
            return OpenedAttachment(
                status=OPENED, attachment=request.attachment, name=row.name, images=images, message=SHOWN_TEXT
            )
        parts = document_parts(row.text)
        if request.part > parts:
            return OpenedAttachment(status=INVALID, message=f"The document has {parts} parts.")
        return OpenedAttachment(
            status=OPENED,
            attachment=request.attachment,
            name=row.name,
            text=document_part(row.text, request.part),
            part=request.part,
            parts=parts,
        )


__all__ = ["AttachmentToolkit", "OpenAttachmentArguments", "attached_tokens"]
