"""Test the media tools: what the LLM is offered, how its calls are checked, and what is made, saved and charged."""

import base64
from typing import Optional
from unittest.mock import MagicMock, patch

import openai
from openai.types import ImagesResponse
from openai.types.chat import ChatCompletion

from smarter.apps.backoffice.llmtool.media.files import MEDIA_PATH_PATTERN
from smarter.apps.backoffice.llmtool.media.toolkit import (
    BLOCKED_TEXT,
    CREATE_IMAGE,
    EDIT_IMAGE,
    FAILED_TEXT,
    IMAGES_RESOURCE_NAME,
    LIMIT_TEXT,
    SPEAK,
    SPEECH_RESOURCE_NAME,
    UNAVAILABLE_TEXT,
    MediaToolkit,
    MediaToolResult,
    conversation_image_urls,
    media_made,
    media_results,
)
from smarter.apps.backoffice.llmtool.toolkit import ToolWait
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    tool_result_message,
)
from smarter.apps.core.account.models import ChargeTypes
from smarter.apps.core.infrastructure.providers import configure_provider
from smarter.apps.core.infrastructure.providers.memory import InMemoryProvider
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.media import (
    SAMLLMClientSpecConfigMedia,
)
from smarter.lib import json
from smarter.lib.openai.messages import text_part, user_message
from smarter.lib.unittest.base_classes import SmarterTestBase

TOOLKIT = "smarter.apps.backoffice.llmtool.media.toolkit"
"""The toolkit's module, whose imports the tests patch."""

CHARGES = "smarter.apps.backoffice.llmtool.media.charges"
"""The module that journals and charges each file, whose imports the tests patch."""

QUEUE = "smarter.apps.backoffice.prompt.tasks.queue.queue_save_prompt_media"
"""The queue function that saves a file's row, which :func:`save_media` imports."""

PNG = b"\x89PNG\r\n\x1a\nfake image"
MP3 = b"ID3fake recording"

SETTINGS = SAMLLMClientSpecConfigMedia.model_validate(
    {"images": {"model": "gpt-image-2"}, "speech": {"model": "gpt-audio-mini"}, "maxPerConversation": 3}
)
"""An LLMClient that draws and speaks, at most three files per conversation."""


def unchanged(text: str) -> Optional[str]:
    """A screen whose Guardrails let every text through."""
    return text


def blocked(text: str) -> Optional[str]:
    """A screen whose Guardrails block every text."""
    return None


def images_response(content: bytes = PNG, with_image: bool = True) -> ImagesResponse:
    """An images api answer, as OpenAI sends it."""
    data = []
    if with_image:
        data.append({"b64_json": base64.b64encode(content).decode()})
    usage = {
        "input_tokens": 20,
        "input_tokens_details": {"image_tokens": 0, "text_tokens": 20},
        "output_tokens": 270,
        "total_tokens": 290,
    }
    return ImagesResponse.model_validate({"created": 1, "data": data, "usage": usage})


def speech_completion(content: bytes = MP3) -> ChatCompletion:
    """A chat completion with audio output, as OpenAI sends it."""
    message = {
        "role": "assistant",
        "content": None,
        "audio": {"id": "audio_1", "data": base64.b64encode(content).decode(), "expires_at": 1, "transcript": "Hi"},
    }
    choice = {"index": 0, "finish_reason": "stop", "message": message}
    usage = {"prompt_tokens": 30, "completion_tokens": 40, "total_tokens": 70}
    completion = {
        "id": "c1",
        "object": "chat.completion",
        "created": 1,
        "model": "gpt-audio-mini",
        "choices": [choice],
        "usage": usage,
    }
    return ChatCompletion.model_validate(completion)


def made_result(url: str, image: Optional[int] = 1) -> SmarterThreadMessage:
    """A media tool's result in a thread, for a file that was made."""
    result = MediaToolResult(status="created", url=url, markdown=f"![x]({url})", image=image)
    return tool_result_message(json.dumps(result.model_dump()), "call_1", CREATE_IMAGE)


class TestMediaToolkit(SmarterTestBase):
    """Test the toolkit of the media tools."""

    def setUp(self):
        super().setUp()
        self.storage_provider = InMemoryProvider()
        configure_provider(lambda: self.storage_provider)
        self.addCleanup(configure_provider, None)
        self.client = MagicMock()
        self.client.images.generate.return_value = images_response()
        self.client.images.edit.return_value = images_response(b"\x89PNGedited")
        self.client.chat.completions.create.return_value = speech_completion()
        self.provider = MagicMock()
        self.provider.name = "openai"
        self.provider.record_locator = "provider-1"
        self.patches: dict[str, MagicMock] = {}
        for module, name, value in (
            (TOOLKIT, "media_provider", self.provider),
            (TOOLKIT, "speaks_openai", True),
            (TOOLKIT, "media_client", self.client),
            (CHARGES, "charge_model_call", None),
            (CHARGES, "journal_model_call", "journal-key"),
        ):
            patcher = patch(f"{module}.{name}", return_value=value)
            self.patches[name] = patcher.start()
            self.addCleanup(patcher.stop)
        queue = patch(QUEUE)
        self.queue = queue.start()
        self.addCleanup(queue.stop)

    def toolkit(
        self,
        messages: Optional[list[SmarterThreadMessage]] = None,
        settings: SAMLLMClientSpecConfigMedia = SETTINGS,
        screen_text=unchanged,
    ) -> MediaToolkit:
        """A toolkit of an LLMClient that draws and speaks."""
        return MediaToolkit(
            llmclient_locator="llmclient-4",
            prompt_id=11,
            settings=settings,
            default_provider="openai",
            owner=None,
            messages=messages or [],
            charged_locators=["llmclient-4", "user-1", "account-1"],
            user_id=1,
            screen_text=screen_text,
        )

    def stored(self, url: str) -> bytes:
        """Return the content that the storage holds for a file's link."""
        match = MEDIA_PATH_PATTERN.search(url)
        assert match is not None
        key = f"chat-media/{match.group('token')}.{match.group('extension')}"
        return self.storage_provider.storage.objects[key].content

    def test_the_tools_that_are_offered(self):
        toolkit = self.toolkit()
        self.assertEqual(toolkit.offered(), [CREATE_IMAGE, EDIT_IMAGE, SPEAK])
        names = [tool["function"]["name"] for tool in toolkit.tools]
        self.assertEqual(names, [CREATE_IMAGE, EDIT_IMAGE, SPEAK])
        self.assertTrue(toolkit.owns(EDIT_IMAGE))
        self.assertFalse(toolkit.owns("get_weather"))
        speech_only = SAMLLMClientSpecConfigMedia.model_validate({"speech": {}})
        self.assertEqual(self.toolkit(settings=speech_only).offered(), [SPEAK])
        transcription_only = SAMLLMClientSpecConfigMedia.model_validate({"transcription": {}})
        self.assertEqual(self.toolkit(settings=transcription_only).offered(), [])

    def test_the_protocol(self):
        """A file needs nobody's agreement of its own, is budgeted to the LLMClient, and is never cached."""
        toolkit = self.toolkit()
        self.assertEqual(toolkit.display_name(SPEAK), SPEAK)
        self.assertEqual(toolkit.resource_name(CREATE_IMAGE), IMAGES_RESOURCE_NAME)
        self.assertEqual(toolkit.resource_name(EDIT_IMAGE), IMAGES_RESOURCE_NAME)
        self.assertEqual(toolkit.resource_name(SPEAK), SPEECH_RESOURCE_NAME)
        self.assertIsNone(toolkit.resource_name("get_weather"))
        self.assertEqual(toolkit.waits_for(CREATE_IMAGE), ToolWait.NONE)
        self.assertEqual(toolkit.budget_resource(CREATE_IMAGE), "llmclient-4")
        answer = toolkit.answer(CREATE_IMAGE, {"prompt": "a red apple"})
        self.assertEqual(answer.output["status"], "created")  # type: ignore[index,call-overload]
        self.assertEqual(answer.resource_locators, [])
        self.assertFalse(toolkit.cacheable(CREATE_IMAGE, answer))

    def test_create_an_image(self):
        """The image is saved, its row is queued, and the LLM gets its link and Markdown, numbered 1."""
        toolkit = self.toolkit()
        result = toolkit.call(CREATE_IMAGE, json.dumps({"prompt": "a red apple"}))
        assert isinstance(result, dict)
        self.assertEqual(result["status"], "created")
        self.assertEqual(result["image"], 1)
        url = str(result["url"])
        self.assertRegex(url, r"/chat-media/[A-Za-z0-9_-]+\.png$")
        self.assertEqual(result["markdown"], f"![Image 1]({url})")
        self.assertEqual(self.stored(url), PNG)
        kwargs = self.client.images.generate.call_args.kwargs
        self.assertEqual(kwargs["model"], "gpt-image-2")
        self.assertEqual(kwargs["prompt"], "a red apple")
        self.assertEqual(kwargs["size"], "1024x1024")
        self.assertEqual(kwargs["quality"], "low")
        prompt_id, kind, token, object_key, content_type, extension, size = self.queue.call_args.args
        self.assertEqual((prompt_id, kind, content_type, extension, size), (11, "image", "image/png", "png", len(PNG)))
        self.assertEqual(object_key, f"chat-media/{token}.png")

    def test_a_file_is_journaled_and_charged_as_media(self):
        toolkit = self.toolkit()
        toolkit.call(CREATE_IMAGE, {"prompt": "a red apple"})
        journal = self.patches["journal_model_call"].call_args.kwargs
        self.assertEqual(journal["resource_locator"], "llmclient-4")
        self.assertEqual(journal["request"], {"provider": "openai", "model": "gpt-image-2", "media": "image"})
        self.assertEqual(journal["response"]["usage"]["totalTokens"], 290)
        charge = self.patches["charge_model_call"].call_args
        self.assertEqual(charge.args, (["llmclient-4", "user-1", "account-1", "provider-1"], 20, 270, 290))
        self.assertEqual(charge.kwargs["charge_type"], ChargeTypes.MEDIA)
        self.assertEqual(charge.kwargs["journal_key"], "journal-key")
        self.assertEqual(charge.kwargs["model"], "gpt-image-2")

    def test_speak(self):
        """A text is read aloud by chat completions with audio, and saved as MP3."""
        toolkit = self.toolkit()
        result = toolkit.call(SPEAK, {"text": "Hello there"})
        assert isinstance(result, dict)
        self.assertEqual(result["status"], "created")
        self.assertIsNone(result["image"])
        url = str(result["url"])
        self.assertTrue(url.endswith(".mp3"))
        self.assertEqual(result["markdown"], f"![Recording]({url})")
        self.assertEqual(self.stored(url), MP3)
        kwargs = self.client.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs["model"], "gpt-audio-mini")
        self.assertEqual(kwargs["audio"], {"voice": "alloy", "format": "mp3"})
        self.assertEqual(kwargs["modalities"], ["text", "audio"])
        self.assertEqual(kwargs["messages"][1]["content"], "Hello there")

    def test_edit_an_attached_image(self):
        """Image 1 is the one that the visitor attached, as a data url; the change is image 2."""
        attached = "data:image/jpeg;base64," + base64.b64encode(b"jpeg photo").decode()
        image_part = {"type": "image_url", "image_url": {"url": attached}}
        messages: list[SmarterThreadMessage] = [user_message([text_part("Make it blue"), image_part])]  # type: ignore[list-item]
        toolkit = self.toolkit(messages)
        result = toolkit.call(EDIT_IMAGE, {"image": 1, "prompt": "make the sky blue"})
        assert isinstance(result, dict)
        self.assertEqual(result["status"], "created")
        self.assertEqual(result["image"], 2)
        kwargs = self.client.images.edit.call_args.kwargs
        self.assertEqual(kwargs["image"], ("image.jpg", b"jpeg photo", "image/jpeg"))
        self.assertEqual(kwargs["prompt"], "make the sky blue")
        self.assertEqual(self.stored(str(result["url"])), b"\x89PNGedited")

    def test_edit_an_image_made_earlier(self):
        """An image made in the same prompt is read back from the storage."""
        toolkit = self.toolkit()
        toolkit.call(CREATE_IMAGE, {"prompt": "a red apple"})
        result = toolkit.call(EDIT_IMAGE, {"image": 1, "prompt": "make it green"})
        assert isinstance(result, dict)
        self.assertEqual(result["image"], 2)
        upload = self.client.images.edit.call_args.kwargs["image"]
        self.assertEqual(upload, ("image.png", PNG, "image/png"))

    def test_edit_an_image_that_does_not_exist(self):
        toolkit = self.toolkit()
        result = toolkit.call(EDIT_IMAGE, {"image": 3, "prompt": "make it green"})
        assert isinstance(result, dict)
        self.assertEqual(result["status"], "invalid")
        self.assertIn("no image 3", str(result["message"]))
        self.client.images.edit.assert_not_called()

    def test_edit_an_image_that_was_deleted(self):
        """An image whose file is gone can't be changed."""
        url = "https://platform.example.com/chat-media/abc.png"
        toolkit = self.toolkit([made_result(url)])
        result = toolkit.call(EDIT_IMAGE, {"image": 1, "prompt": "make it green"})
        assert isinstance(result, dict)
        self.assertEqual(result["status"], "invalid")

    def test_a_guardrail_blocks_the_text(self):
        toolkit = self.toolkit(screen_text=blocked)
        for function_name, arguments in (
            (CREATE_IMAGE, {"prompt": "x"}),
            (SPEAK, {"text": "x"}),
        ):
            result = toolkit.call(function_name, arguments)
            self.assertEqual(
                result, {"status": "refused", "url": "", "markdown": "", "image": None, "message": BLOCKED_TEXT}
            )
        attached = "data:image/png;base64," + base64.b64encode(PNG).decode()
        image_part = {"type": "image_url", "image_url": {"url": attached}}
        toolkit = self.toolkit([user_message([image_part])], screen_text=blocked)  # type: ignore[list-item]
        result = toolkit.call(EDIT_IMAGE, {"image": 1, "prompt": "x"})
        assert isinstance(result, dict)
        self.assertEqual(result["message"], BLOCKED_TEXT)
        self.client.images.generate.assert_not_called()

    def test_the_conversations_limit(self):
        """Files that the thread made count, and so do those of this prompt."""
        url = "https://platform.example.com/chat-media/abc.png"
        toolkit = self.toolkit([made_result(url), made_result(url, image=2)])
        first = toolkit.call(SPEAK, {"text": "one"})
        assert isinstance(first, dict)
        self.assertEqual(first["status"], "created")
        second = toolkit.call(SPEAK, {"text": "two"})
        assert isinstance(second, dict)
        self.assertEqual(second["status"], "refused")
        self.assertEqual(second["message"], LIMIT_TEXT)

    def test_invalid_calls(self):
        toolkit = self.toolkit()
        unknown = toolkit.call("get_weather", {})
        assert isinstance(unknown, dict)
        self.assertEqual(unknown["status"], "invalid")
        empty = toolkit.call(CREATE_IMAGE, {"prompt": ""})
        assert isinstance(empty, dict)
        self.assertEqual(empty["status"], "invalid")
        self.assertIn("prompt", str(empty["message"]))
        not_json = toolkit.call(SPEAK, "{not json")
        assert isinstance(not_json, dict)
        self.assertEqual(not_json["status"], "invalid")
        speech_only = SAMLLMClientSpecConfigMedia.model_validate({"speech": {}})
        not_offered = self.toolkit(settings=speech_only).call(CREATE_IMAGE, {"prompt": "x"})
        assert isinstance(not_offered, dict)
        self.assertEqual(not_offered["status"], "invalid")

    def test_a_provider_that_is_not_available(self):
        self.patches["media_provider"].return_value = None
        result = self.toolkit().call(CREATE_IMAGE, {"prompt": "x"})
        assert isinstance(result, dict)
        self.assertEqual((result["status"], result["message"]), ("failed", UNAVAILABLE_TEXT))
        self.patches["media_provider"].return_value = self.provider
        self.patches["speaks_openai"].return_value = False
        result = self.toolkit().call(CREATE_IMAGE, {"prompt": "x"})
        assert isinstance(result, dict)
        self.assertEqual(result["message"], UNAVAILABLE_TEXT)

    def test_the_provider_fails(self):
        """A refusal, or an answer without a file, is told to the LLM, and nothing is charged."""
        request = MagicMock()
        self.client.images.generate.side_effect = openai.APIConnectionError(request=request)
        result = self.toolkit().call(CREATE_IMAGE, {"prompt": "x"})
        assert isinstance(result, dict)
        self.assertEqual((result["status"], result["message"]), ("failed", FAILED_TEXT))
        self.client.images.generate.side_effect = None
        self.client.images.generate.return_value = images_response(with_image=False)
        result = self.toolkit().call(CREATE_IMAGE, {"prompt": "x"})
        assert isinstance(result, dict)
        self.assertEqual(result["status"], "failed")
        self.patches["charge_model_call"].assert_not_called()

    def test_the_storage_fails(self):
        """A file that can't be saved is charged, since the provider made it, but the LLM is told."""
        self.storage_provider.storage.fail = "the storage is down"
        result = self.toolkit().call(CREATE_IMAGE, {"prompt": "x"})
        assert isinstance(result, dict)
        self.assertEqual(result["status"], "failed")
        self.assertIn("could not be saved", str(result["message"]))
        self.patches["charge_model_call"].assert_called_once()
        self.queue.assert_not_called()


class TestMediaThread(SmarterTestBase):
    """Test what the toolkit reads from a conversation's thread."""

    def test_media_results_and_made(self):
        url = "https://platform.example.com/chat-media/abc.png"
        refused = MediaToolResult(status="refused", message=LIMIT_TEXT)
        messages: list[SmarterThreadMessage] = [
            user_message("Draw an apple"),
            made_result(url),
            tool_result_message(json.dumps(refused.model_dump()), "call_2", SPEAK),
            tool_result_message("not json", "call_3", SPEAK),
            tool_result_message(json.dumps({"status": "created"}), "call_4", "get_weather"),
        ]
        results = media_results(messages)
        self.assertEqual([result.status for result in results], ["created", "refused"])
        self.assertEqual(media_made(messages), 1)

    def test_conversation_image_urls(self):
        """Attached images and made images are numbered in their order; recordings aren't images."""
        attached = "data:image/png;base64,aGk="
        image_part = {"type": "image_url", "image_url": {"url": attached}}
        made = "https://platform.example.com/chat-media/abc.png"
        recording = "https://platform.example.com/chat-media/def.mp3"
        messages: list[SmarterThreadMessage] = [
            user_message([image_part]),  # type: ignore[list-item]
            made_result(made, image=2),
            made_result(recording, image=None),
        ]
        self.assertEqual(conversation_image_urls(messages), [attached, made])
