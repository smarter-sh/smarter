"""
The LLM's media tools, with which it draws an image, changes one, or reads a text aloud.

The harness offers them in every prompt of an LLMClient whose manifest has ``spec.config.media``, and Smarter answers
them itself. **The manifest chooses the Provider, the model and its settings**, e.g. an image's size or a voice, and
the LLM writes only the content: a description, a change, or a text. Each one passes the LLMClient's output
Guardrails first, as the reply that it becomes.

An image to change is named by its number: the n-th image of the conversation, counting those that the visitor
attached and those that the tools made, in order. So the LLM changes a visitor's photo, or its own last drawing,
without ever handling a file.

A file is saved privately in the platform's storage, and the LLM gets its link, and the Markdown that shows it, which
Smarter Chat renders as an image or an audio player (:mod:`smarter.apps.backoffice.llmtool.media.files`). Each call is
journaled, and charged as ``media`` to the LLMClient, its Provider, and whoever pays for the prompt, once the
LLMClient's budget allows it. ``spec.config.media.maxPerConversation`` caps the files of one conversation, counted from
the results in its thread, so no table keeps count.

What the LLM wrote, and the files, are a person's content, so nothing here logs them.
"""

from typing import Callable, Literal, Optional, Union

import openai
from django.contrib.auth.models import AnonymousUser, User
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from smarter.apps.backoffice.llmtool.toolkit import ToolCallAnswer, ToolWait
from smarter.apps.backoffice.prompt.models.prompt_media import PromptMedia
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    content_of,
    role_of,
)
from smarter.apps.core.infrastructure.exceptions import (
    InfrastructureNotReadyError,
    StorageServiceError,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.media import (
    SAMLLMClientSpecConfigMedia,
)
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import content_text
from smarter.lib.openai.tools import arguments_of, function_tool, validation_errors
from smarter.lib.typing import SmarterDictType

from .calls import (
    MadeMedia,
    MediaCallError,
    SourceImage,
    create_image,
    edit_image,
    speak,
)
from .charges import MediaPayer, MediaUsage, charge_media
from .files import (
    attached_image_urls,
    image_of_data_url,
    image_of_media_url,
    save_media,
)
from .providers import (
    media_client,
    media_provider,
    speaks_openai,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])

FUNCTION_NAME_PREFIX = "smarter_media_"
"""The prefix of the media tools' function names."""

CREATE_IMAGE = f"{FUNCTION_NAME_PREFIX}create_image"
"""The tool that draws an image from a description."""

EDIT_IMAGE = f"{FUNCTION_NAME_PREFIX}edit_image"
"""The tool that changes an image of the conversation."""

SPEAK = f"{FUNCTION_NAME_PREFIX}speak"
"""The tool that reads a text aloud."""

IMAGES_RESOURCE_NAME = "images"
"""The resource that people see for the image tools, e.g. on a request for approval."""

SPEECH_RESOURCE_NAME = "speech"
"""The resource that people see for :data:`SPEAK`, e.g. on a request for approval."""

MAXIMUM_PROMPT_LENGTH = 4_000
"""The longest description or change that the LLM may write."""

MAXIMUM_SPEECH_LENGTH = 4_000
"""The longest text that the LLM may have read aloud."""

CREATED = "created"
"""The status of a file that was made."""

REFUSED = "refused"
"""The status of a request that a limit or a Guardrail refused."""

INVALID = "invalid"
"""The status of a request whose arguments are not valid."""

FAILED = "failed"
"""The status of a request that the Provider, or the storage, failed to carry out."""

LIMIT_TEXT = (
    "Nothing was made: this conversation has made the most images and recordings that the LLMClient allows. Tell "
    "the person that you can't make another one."
)
"""The answer to a call past ``spec.config.media.maxPerConversation``."""

BLOCKED_TEXT = "Nothing was made: one of the LLMClient's Guardrails blocked the text."
"""The answer to a call whose text a Guardrail blocked."""

UNAVAILABLE_TEXT = "Nothing was made: the provider that makes it isn't available. Tell the person to try later."
"""The answer when the manifest's Provider can't be used, e.g. it was deactivated after apply."""

FAILED_TEXT = "Nothing was made: the provider refused or failed the request. Tell the person, and don't try again."
"""The answer when the Provider refused or failed the request, e.g. its own content policy refused it."""


class CreateImageArguments(BaseModel):
    """The arguments of :data:`CREATE_IMAGE`."""

    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(
        min_length=1,
        max_length=MAXIMUM_PROMPT_LENGTH,
        description="A complete description of the image: its subject, style, colors and composition.",
    )


class EditImageArguments(BaseModel):
    """The arguments of :data:`EDIT_IMAGE`."""

    model_config = ConfigDict(extra="forbid")

    image: int = Field(
        ge=1,
        description=(
            "Which image to change: its number among the images of this conversation, counting from 1, in order, "
            "both those that the person attached and those that you made. The last one is the highest number."
        ),
    )
    prompt: str = Field(
        min_length=1,
        max_length=MAXIMUM_PROMPT_LENGTH,
        description="What to change, and what to keep, in plain words.",
    )


class SpeakArguments(BaseModel):
    """The arguments of :data:`SPEAK`."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(
        min_length=1,
        max_length=MAXIMUM_SPEECH_LENGTH,
        description="The text to read aloud, exactly as it should be spoken.",
    )


class MediaToolResult(BaseModel):
    """What a media tool tells the LLM."""

    status: Literal["created", "refused", "invalid", "failed"] = Field(description="What happened.")
    url: str = Field(default="", description="The file's link.")
    markdown: str = Field(default="", description="The Markdown that shows the file in the chat.")
    image: Optional[int] = Field(default=None, description="An image's number, with which it can be changed.")
    message: str = Field(default="", description="Why nothing was made, or what to correct.")


TOOLS: dict[str, tuple[type[BaseModel], str]] = {
    CREATE_IMAGE: (
        CreateImageArguments,
        "Draws an image from your description, and returns its link and the Markdown that shows it. Put the "
        "Markdown in your answer, where the image belongs. Draw only when the person asks for an image.",
    ),
    EDIT_IMAGE: (
        EditImageArguments,
        "Changes an image of this conversation, one that the person attached or one that you made, and returns the "
        "new image's link and the Markdown that shows it. Put the Markdown in your answer. The original is kept.",
    ),
    SPEAK: (
        SpeakArguments,
        "Reads a text aloud, and returns the recording's link and the Markdown that plays it. Put the Markdown in "
        "your answer. Use it only when the person asks to hear something.",
    ),
}
"""Each media tool's function name, the model of its arguments, and what the LLM reads about it."""


def media_results(messages: list[SmarterThreadMessage]) -> list[MediaToolResult]:
    """
    Return the results of the media tools in a conversation's thread, in their order.

    :param messages: The conversation's thread.
    :returns: Each result that the thread holds, whatever its status.
    """
    results = []
    for message in messages:
        if role_of(message) != OpenAIMessageKeys.TOOL_MESSAGE_KEY:
            continue
        fields = dict(message)
        name = fields.get(OpenAIMessageKeys.MESSAGE_NAME_KEY)
        if name not in TOOLS:
            continue
        text = content_text(content_of(message))
        try:
            result = MediaToolResult.model_validate(json.loads(text))
        except (json.JSONDecodeError, ValidationError):
            continue
        results.append(result)
    return results


def media_made(messages: list[SmarterThreadMessage]) -> int:
    """
    Return how many files a conversation made: the results of media tools in its thread that say they were created.

    :param messages: The conversation's thread.
    :returns: The count.
    """
    made = 0
    for result in media_results(messages):
        if result.status == CREATED:
            made += 1
    return made


def conversation_image_urls(messages: list[SmarterThreadMessage]) -> list[str]:
    """
    Return the urls of a conversation's images, in their order: those that the visitor attached, and those made.

    The first is image 1 of :data:`EDIT_IMAGE`.

    :param messages: The conversation's thread.
    :returns: Data urls of attached images, and the links of made images.
    """
    urls = []
    for message in messages:
        urls.extend(attached_image_urls(message))
        if role_of(message) != OpenAIMessageKeys.TOOL_MESSAGE_KEY:
            continue
        for result in media_results([message]):
            if result.status == CREATED and result.image is not None:
                urls.append(result.url)
    return urls


class MediaToolkit:
    """
    The media tools of one prompt, for one LLMClient.

    :param llmclient_locator: The LLMClient's record locator, which its budget applies to, and the journal names.
    :param prompt_id: The id of the prompt that makes the files, whose rows name it.
    :param settings: The LLMClient's ``spec.config.media``.
    :param default_provider: The LLMClient's own Provider, for a kind of media that names none.
    :param owner: The LLMClient's owner, who must be able to read the Provider.
    :param messages: The conversation's thread, from which the files made and the images are counted.
    :param charged_locators: The record locators that pay for the prompt: the LLMClient, the person billed, their
        account, and the Smarter API key, if any. Each file is charged to them, and to its Provider.
    :param user_id: The id of the user billed, for the journal.
    :param screen_text: Runs the LLMClient's output Guardrails on a text, and returns it, redacted if a Guardrail
        redacted it, or None if one blocked it.
    """

    def __init__(  # pylint: disable=too-many-arguments
        self,
        *,
        llmclient_locator: str,
        prompt_id: int,
        settings: SAMLLMClientSpecConfigMedia,
        default_provider: Optional[str],
        owner: Optional[Union[User, AnonymousUser]],
        messages: list[SmarterThreadMessage],
        charged_locators: list[str],
        user_id: Optional[int],
        screen_text: Callable[[str], Optional[str]],
    ):
        self.llmclient_locator = llmclient_locator
        self.prompt_id = prompt_id
        self.settings = settings
        self.default_provider = default_provider
        self.owner = owner
        self.messages = messages
        self.charged_locators = charged_locators
        self.user_id = user_id
        self.screen_text = screen_text
        self.made = media_made(messages)
        self.made_image_urls: list[str] = []

    def offered(self) -> list[str]:
        """
        Return the function names of the media tools that the manifest sets up.

        :returns: :data:`CREATE_IMAGE` and :data:`EDIT_IMAGE` when the manifest has ``images``, and :data:`SPEAK`
            when it has ``speech``.
        """
        names = []
        if self.settings.images is not None:
            names.append(CREATE_IMAGE)
            names.append(EDIT_IMAGE)
        if self.settings.speech is not None:
            names.append(SPEAK)
        return names

    @property
    def tools(self) -> list[SmarterDictType]:
        """
        Return the media tools that the LLM may call, as the OpenAI api expects them.

        :returns: The tools of :meth:`offered`.
        """
        tools = []
        for name in self.offered():
            model, description = TOOLS[name]
            tools.append(function_tool(name, description, model))
        return tools

    def owns(self, function_name: str) -> bool:
        """
        Return whether a function is one of this toolkit's.

        See :class:`~smarter.apps.backoffice.llmtool.toolkit.Toolkit`.

        :param function_name: The function that the LLM called.
        :returns: True for the media tools that this prompt offers.
        """
        return function_name in self.offered()

    def display_name(self, function_name: str) -> str:
        """
        Return a media tool's function name, which is already the name that people see.

        :param function_name: The function that the LLM called.
        :returns: The function's name.
        """
        return function_name

    def resource_name(self, function_name: str) -> Optional[str]:
        """
        Return the kind of media that a tool makes, which a request for approval shows.

        A tool with a resource may wait for an approver, when ``spec.config.approval.tools`` names its function, e.g.
        ``smarter_media_*``.

        :param function_name: The function that the LLM called.
        :returns: :data:`IMAGES_RESOURCE_NAME` for the image tools, :data:`SPEECH_RESOURCE_NAME` for :data:`SPEAK`,
            or None for any other function.
        """
        if function_name in (CREATE_IMAGE, EDIT_IMAGE):
            return IMAGES_RESOURCE_NAME
        if function_name == SPEAK:
            return SPEECH_RESOURCE_NAME
        return None

    def waits_for(self, function_name: str, arguments: Optional[SmarterDictType] = None) -> ToolWait:
        """
        Return who must agree to a call before it runs: nobody, unless the LLMClient's approval settings name it.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments, or None if they aren't known yet.
        :returns: :attr:`~smarter.apps.backoffice.llmtool.toolkit.ToolWait.NONE`.
        """
        return ToolWait.NONE

    def budget_resource(self, function_name: str) -> Optional[str]:
        """
        Return the LLMClient's record locator, whose budget must allow a file before it is made.

        :param function_name: The function that the LLM called.
        :returns: The LLMClient's record locator.
        """
        return self.llmclient_locator

    def answer(self, function_name: str, arguments: SmarterDictType) -> ToolCallAnswer:
        """
        Answer a media tool's call, which charges its own ``media`` charges.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments.
        :returns: The result.
        """
        output = self.call(function_name, arguments)
        return ToolCallAnswer(output=output)

    def cacheable(self, function_name: str, result: ToolCallAnswer) -> bool:
        """
        Return False: each call makes a new file.

        :param function_name: The function that the LLM called.
        :param result: The call's result.
        :returns: False.
        """
        return False

    def call(self, function_name: str, arguments: Union[SmarterDictType, str, None] = None) -> JsonValue:
        """
        Answer a call of one of the media tools.

        :param function_name: The function that the LLM called.
        :param arguments: Its arguments, as a dict or a JSON string.
        :returns: A :class:`MediaToolResult`, as JSON.
        """
        if function_name not in self.offered():
            return self.result(INVALID, f"{function_name} is not a media tool of this assistant.")
        model, _ = TOOLS[function_name]
        try:
            request = model.model_validate(arguments_of(arguments))
        except (ValueError, ValidationError) as e:
            message = str(e)
            if isinstance(e, ValidationError):
                message = "; ".join(validation_errors(e))
            return self.result(INVALID, message)
        if self.made >= self.settings.maxPerConversation:
            logger.info("llmclient %s: a file past the conversation's limit was refused", self.llmclient_locator)
            return self.result(REFUSED, LIMIT_TEXT)
        if isinstance(request, CreateImageArguments):
            return self.create_image(request)
        if isinstance(request, EditImageArguments):
            return self.edit_image(request)
        if isinstance(request, SpeakArguments):
            return self.speak(request)
        return self.result(INVALID, f"{function_name} is not a media tool of this assistant.")

    def create_image(self, request: CreateImageArguments) -> JsonValue:
        """
        Draw an image, unless a Guardrail blocks its description.

        :param request: The description that the LLM wrote.
        :returns: A :class:`MediaToolResult`, as JSON.
        """
        images = self.settings.images
        if images is None:
            return self.result(INVALID, f"{CREATE_IMAGE} is not a media tool of this assistant.")
        prompt = self.screen_text(request.prompt)
        if prompt is None:
            return self.result(REFUSED, BLOCKED_TEXT)
        return self.make(
            PromptMedia.Kinds.IMAGE,
            images.provider,
            images.model,
            lambda client: create_image(client, images, prompt),
        )

    def edit_image(self, request: EditImageArguments) -> JsonValue:
        """
        Change an image of the conversation, unless a Guardrail blocks the change, or there is no such image.

        :param request: The image's number, and the change that the LLM wrote.
        :returns: A :class:`MediaToolResult`, as JSON.
        """
        images = self.settings.images
        if images is None:
            return self.result(INVALID, f"{EDIT_IMAGE} is not a media tool of this assistant.")
        source = self.conversation_image(request.image)
        if source is None:
            return self.result(INVALID, f"This conversation has no image {request.image} that can be changed.")
        prompt = self.screen_text(request.prompt)
        if prompt is None:
            return self.result(REFUSED, BLOCKED_TEXT)
        return self.make(
            PromptMedia.Kinds.IMAGE,
            images.provider,
            images.model,
            lambda client: edit_image(client, images, source, prompt),
        )

    def speak(self, request: SpeakArguments) -> JsonValue:
        """
        Read a text aloud, unless a Guardrail blocks it.

        :param request: The text that the LLM wrote.
        :returns: A :class:`MediaToolResult`, as JSON.
        """
        speech = self.settings.speech
        if speech is None:
            return self.result(INVALID, f"{SPEAK} is not a media tool of this assistant.")
        text = self.screen_text(request.text)
        if text is None:
            return self.result(REFUSED, BLOCKED_TEXT)
        return self.make(
            PromptMedia.Kinds.SPEECH,
            speech.provider,
            speech.model,
            lambda client: speak(client, speech, text),
        )

    def image_urls(self) -> list[str]:
        """
        Return the urls of the conversation's images, numbered from 1: the thread's, then those made in this prompt.

        :returns: The urls.
        """
        urls = conversation_image_urls(self.messages)
        for url in self.made_image_urls:
            if url not in urls:
                urls.append(url)
        return urls

    def conversation_image(self, number: int) -> Optional[SourceImage]:
        """
        Return an image of the conversation, by its number.

        :param number: The image's number, from 1.
        :returns: The image, or None if there is no such image, or it can't be read.
        """
        urls = self.image_urls()
        if number > len(urls):
            return None
        url = urls[number - 1]
        image = image_of_data_url(url)
        if image is not None:
            return image
        try:
            image = image_of_media_url(url)
        except (StorageServiceError, InfrastructureNotReadyError) as e:
            logger.warning("llmclient %s: could not read image %s: %s", self.llmclient_locator, number, e)
            return None
        return image

    def make(
        self,
        kind: str,
        provider_name: Optional[str],
        model: str,
        call: Callable[[openai.OpenAI], MadeMedia],
    ) -> JsonValue:
        """
        Make a file with the manifest's Provider, save it, journal it and charge it.

        :param kind: :attr:`PromptMedia.Kinds.IMAGE` or :attr:`PromptMedia.Kinds.SPEECH`.
        :param provider_name: The Provider that the manifest names for this kind, or None for the LLMClient's own.
        :param model: The model.
        :param call: Makes the file with the Provider's client.
        :returns: A :class:`MediaToolResult`, as JSON.
        """
        name = provider_name or self.default_provider
        provider = media_provider(name, self.owner)
        if provider is None or not speaks_openai(provider):
            logger.warning("llmclient %s: media provider %s is not available", self.llmclient_locator, name)
            return self.result(FAILED, UNAVAILABLE_TEXT)
        try:
            made = call(media_client(provider))
        except (openai.OpenAIError, MediaCallError) as e:
            logger.warning("llmclient %s: provider %s made no %s: %s", self.llmclient_locator, name, kind, type(e))
            return self.result(FAILED, FAILED_TEXT)
        self.charge(kind, provider.name, provider.record_locator, model, made)
        try:
            saved = save_media(self.prompt_id, kind, made)
        except (StorageServiceError, InfrastructureNotReadyError) as e:
            logger.error("llmclient %s: could not save a %s: %s", self.llmclient_locator, kind, e)
            return self.result(FAILED, "Nothing was made: the file could not be saved. Tell the person to try later.")
        self.made += 1
        logger.info("llmclient %s: made a %s", self.llmclient_locator, kind)
        if kind == PromptMedia.Kinds.SPEECH:
            markdown = f"![Recording]({saved.url})"
            return self.result(CREATED, "", url=saved.url, markdown=markdown)
        self.made_image_urls.append(saved.url)
        number = len(self.image_urls())
        markdown = f"![Image {number}]({saved.url})"
        return self.result(CREATED, "", url=saved.url, markdown=markdown, image=number)

    def charge(self, kind: str, provider_name: str, provider_locator: str, model: str, made: MadeMedia) -> None:
        """
        Journal a file's call to its Provider, and charge its tokens as ``media``.

        :param kind: What was made.
        :param provider_name: The Provider's name, to price the tokens.
        :param provider_locator: The Provider's record locator, which is charged too.
        :param model: The model, to price the tokens.
        :param made: The file, with the tokens that the Provider reported.
        """
        payer = MediaPayer(self.llmclient_locator, self.charged_locators, self.user_id)
        usage = MediaUsage(made.prompt_tokens, made.completion_tokens, made.total_tokens)
        charge_media(
            self.charge,
            payer,
            kind=kind,
            provider_name=provider_name,
            provider_locator=provider_locator,
            model=model,
            usage=usage,
        )

    def result(  # pylint: disable=too-many-arguments
        self,
        status: str,
        message: str,
        *,
        url: str = "",
        markdown: str = "",
        image: Optional[int] = None,
    ) -> JsonValue:
        """
        Return what a media tool tells the LLM.

        :param status: What happened.
        :param message: Why nothing was made, or what to correct.
        :param url: The file's link.
        :param markdown: The Markdown that shows it.
        :param image: An image's number.
        :returns: A :class:`MediaToolResult`, as JSON.
        """
        result = MediaToolResult(
            status=status,  # type: ignore[arg-type]
            url=url,
            markdown=markdown,
            image=image,
            message=message,
        )
        return result.model_dump(mode="json")


__all__ = [
    "BLOCKED_TEXT",
    "CREATE_IMAGE",
    "EDIT_IMAGE",
    "FAILED_TEXT",
    "FUNCTION_NAME_PREFIX",
    "IMAGES_RESOURCE_NAME",
    "LIMIT_TEXT",
    "SPEAK",
    "SPEECH_RESOURCE_NAME",
    "TOOLS",
    "UNAVAILABLE_TEXT",
    "CreateImageArguments",
    "EditImageArguments",
    "MediaToolResult",
    "MediaToolkit",
    "SpeakArguments",
    "conversation_image_urls",
    "media_made",
    "media_results",
]
