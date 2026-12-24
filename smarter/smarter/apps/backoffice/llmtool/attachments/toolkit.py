"""
The tool with which the LLM opens a file that the person attached earlier in the conversation.

The LLM reads a file when it is sent. Later, the conversation shows it less: an older image becomes a note, a compaction
summarizes the message, and a long document was sent only in part. The tool, ``smarter_attachment_open``, reads the file
again by its number: a part of a document's text, or its images, which the next message shows
(:func:`~smarter.apps.backoffice.llmtool.attachments.view.with_opened_images`).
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
"""What the LLM reads about the tool."""

OPENED = "opened"
INVALID = "invalid"

SHOWN_TEXT = "The next message shows it."
"""The answer to an image, which only a person's message can hold."""


class OpenAttachmentArguments(BaseModel):
    """The arguments of :data:`~.const.OPEN_ATTACHMENT`."""

    model_config = ConfigDict(extra="forbid")

    attachment: int = Field(ge=1, description="The attachment's number, as its message gives it.")
    part: int = Field(default=1, ge=1, description="Which part of a long document to read, counting from 1.")


def attached_tokens(messages: Sequence[SmarterThreadMessage]) -> dict[int, str]:
    """
    Return the files of a conversation.

    :param messages: The conversation's messages.
    :returns: Each file's token, by its number.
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
    The tool that opens a conversation's attached files.

    :param prompt_id: The chat session's Prompt id.
    :param tokens: Each file's token, by its number.
    """

    def __init__(self, prompt_id: int, tokens: dict[int, str]):
        self.prompt_id = prompt_id
        self.tokens = tokens

    @property
    def tools(self) -> list[SmarterDictType]:
        """
        Return the tool, as the OpenAI api expects it.

        :returns: One tool.
        """
        return [function_tool(OPEN_ATTACHMENT, DESCRIPTION, OpenAttachmentArguments)]

    def owns(self, function_name: str) -> bool:
        """
        Return whether a function is this toolkit's.

        :param function_name: The function that the LLM called.
        :returns: True for :data:`~.const.OPEN_ATTACHMENT`.
        """
        return function_name == OPEN_ATTACHMENT

    def display_name(self, function_name: str) -> str:
        """
        Return the function's name, which is already the name that people see.

        :param function_name: The function that the LLM called.
        :returns: The name.
        """
        return function_name

    def resource_name(self, function_name: str) -> Optional[str]:
        """
        Return None: no resource offers the tool.

        :param function_name: The function that the LLM called.
        :returns: None.
        """
        return None

    def waits_for(self, function_name: str, arguments: Optional[SmarterDictType] = None) -> ToolWait:
        """
        Return who must agree to a call: nobody, since the person attached the file for the LLM to read.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments, or None if they aren't known yet.
        :returns: :attr:`~smarter.apps.backoffice.llmtool.toolkit.ToolWait.NONE`.
        """
        return ToolWait.NONE

    def budget_resource(self, function_name: str) -> Optional[str]:
        """
        Return None: opening a file costs nothing by itself.

        :param function_name: The function that the LLM called.
        :returns: None.
        """
        return None

    def cacheable(self, function_name: str, result: ToolCallAnswer) -> bool:
        """
        Return False: the file is one person's.

        :param function_name: The function that the LLM called.
        :param result: The call's result.
        :returns: False.
        """
        return False

    def answer(self, function_name: str, arguments: SmarterDictType) -> ToolCallAnswer:
        """
        Open a file.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments.
        :returns: An :class:`~smarter.apps.backoffice.llmtool.attachments.view.OpenedAttachment`, as JSON.
        """
        opened = self.open(arguments)
        output: JsonValue = opened.model_dump(mode="json", exclude_defaults=True)
        return ToolCallAnswer(output=output)

    def open(self, arguments: SmarterDictType) -> OpenedAttachment:
        """
        Return a file's text, or its images.

        :param arguments: The call's arguments.
        :returns: The file, or what is wrong with the call.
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
