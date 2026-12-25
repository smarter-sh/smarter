"""
Test the files that a person attaches in Smarter Chat, from the upload to the LLM's request.

- the attachment api: :mod:`smarter.apps.backoffice.prompt.views.detailviews.prompt_attachment_view`.
- the worker's task: :mod:`smarter.apps.backoffice.prompt.tasks.attachments`.
- the person's message, the images of each request, and the tool that opens a file again:
  :mod:`smarter.apps.backoffice.llmtool.attachments`.

The storage is in memory, and the task is called directly.
"""

import secrets
from collections.abc import Sequence
from http import HTTPStatus
from typing import Optional, cast
from unittest.mock import MagicMock, patch

import httpx
import openai
from cache_results import lazy_cache
from celery.exceptions import SoftTimeLimitExceeded
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpResponse
from django.test import Client

from smarter.apps.backoffice.llmtool.attachments import service, toolkit, view
from smarter.apps.backoffice.llmtool.attachments.const import (
    MAX_ATTACHMENT_BYTES,
    MAX_ATTACHMENTS_PER_MESSAGE,
    OLD_IMAGE_TEXT,
    OPEN_ATTACHMENT,
    UNAVAILABLE_IMAGE_TEXT,
    UNREADABLE_IMAGE_TEXT,
)
from smarter.apps.backoffice.llmtool.attachments.exceptions import AttachmentError
from smarter.apps.backoffice.llmtool.attachments.toolkit_loader import load_toolkit
from smarter.apps.backoffice.llmtool.media.transcription import (
    Transcript,
    TranscriptionError,
)
from smarter.apps.backoffice.llmtool.tests.attachment_files import (
    PDF_TEXT,
    image_file,
    pdf_file,
    scanned_pdf_file,
)
from smarter.apps.backoffice.llmtool.toolkit import ToolCallAnswer, ToolWait
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiAttachmentResponse,
    PromptChatApiErrorResponse,
)
from smarter.apps.backoffice.prompt.models import PromptMedia
from smarter.apps.backoffice.prompt.tasks.attachments import prepare_prompt_attachment
from smarter.apps.backoffice.prompt.views.detailviews import (
    PromptAttachmentView,
    PromptConfigView,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness import (
    SmarterHarness,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.messages import (
    provider_messages,
)
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
    attachments_of,
    content_of,
    displayed,
    with_attachments,
    without_bookkeeping,
)
from smarter.apps.core.account.models.budget import SmarterBudgetExceededError
from smarter.apps.core.infrastructure.providers import configure_provider
from smarter.apps.core.infrastructure.providers.memory import InMemoryProvider
from smarter.apps.frontoffice.llmclient.api.v1.urls import LLMClientApiV1ReverseViews
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json
from smarter.lib.django.shortcuts import reverse
from smarter.lib.openai.messages import (
    assistant_message,
    content_text,
    tool_message,
    user_message,
)
from smarter.lib.typing import SmarterDictType

from .test_prompt_feedback_view import FeedbackViewTestBase

QUEUE = "smarter.apps.backoffice.prompt.tasks.queue"
TRANSCRIBE = "smarter.apps.backoffice.llmtool.media.transcription.transcribe_recording"
PREPARE = "smarter.apps.backoffice.prompt.tasks.attachments.prepare_file"
CREATE = (
    "smarter.apps.backoffice.provider.services.text_completion.lib.harness.openai.api.openai.chat.completions.create"
)


def named_result(content: str) -> SmarterThreadMessage:
    """Return the tool's result, with its function's name, as the harness adds it to the thread."""
    message = cast(SmarterThreadMessage, {**tool_message(content, "call_1"), "name": OPEN_ATTACHMENT})
    return message


class TestPromptAttachments(FeedbackViewTestBase):
    """Test a file's way from the chat to the LLM."""

    def setUp(self):
        super().setUp()
        self.set_media({"attachments": {}})
        self.provider = InMemoryProvider()
        configure_provider(lambda: self.provider)
        self.addCleanup(configure_provider, None)
        for name in ("prepare_prompt_attachment", "delete_prompt_media_object"):
            patcher = patch(f"{QUEUE}.{name}")
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    def set_media(self, media: Optional[SmarterDictType]) -> None:
        """Set the LLMClient's spec.config.media."""
        LLMClient.objects.filter(pk=self.llmclient.pk).update(media=media)
        self.llmclient.refresh_from_db()
        # update() sends no signal, so the LLMClient that the views cached is dropped here.
        lazy_cache.clear()

    def api(self, body: SmarterDictType) -> HttpResponse:
        """POST JSON to the attachment api of the deployed LLMClient's host."""
        data = {"session_key": self.prompt.session_key, **body}
        return self.post(data, path="/attachments/", view=PromptAttachmentView)

    def upload(self, content: bytes, name: str) -> HttpResponse:
        """Upload a file, as the workbench does."""
        view_name = LLMClientApiV1ReverseViews.attachment_view_by_hashed_id
        url = reverse(
            f"{LLMClientApiV1ReverseViews.namespace}:{view_name}", kwargs={"hashed_id": self.llmclient.hashed_id}
        )
        client = Client()
        client.force_login(self.admin_user)
        response = client.post(
            f"{url}?session_key={self.prompt.session_key}", data={"file": SimpleUploadedFile(name, content)}
        )
        return cast(HttpResponse, response)

    def files(self, response: HttpResponse) -> list[SmarterDictType]:
        """The files of a successful response."""
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        payload = json.loads(response.content)
        PromptChatApiAttachmentResponse.model_validate(payload)
        return payload["data"]["smarter_attachments"]

    def assertRefused(self, response: HttpResponse, status: HTTPStatus, text: str) -> None:
        """The response is the chat contract's error."""
        self.assertEqual(response.status_code, status, response.content[:500])
        error = PromptChatApiErrorResponse.model_validate(json.loads(response.content)).error
        self.assertIn(text, error.description)

    def attach(self, content: bytes, name: str) -> PromptMedia:
        """Upload a file, and prepare it as the worker does."""
        token = self.files(self.upload(content, name))[0]["token"]
        arguments = self.prepare_prompt_attachment.delay.call_args.args  # type: ignore[attr-defined]
        self.assertEqual(arguments[:2], (self.prompt.pk, token))
        prepare_prompt_attachment(*arguments)
        self.assertNotIn(f"chat-uploads/{token}", self.provider.storage.objects)
        return PromptMedia.objects.get(token=token)

    # the api and the worker
    # --------------------------------------------------------------------------
    def test_an_image(self):
        """The chat uploads an image, asks until it is ready, and gets its link and size."""
        uploaded = self.files(self.upload(image_file(size=(64, 32)), "C:\\photos\\me.png"))[0]
        self.assertEqual((uploaded["name"], uploaded["status"]), ("me.png", "processing"))
        token = uploaded["token"]
        self.assertIn(f"chat-uploads/{token}", self.provider.storage.objects)
        waiting = self.files(self.api({"smarter_attachments": [token]}))[0]
        self.assertEqual(waiting["status"], "processing")
        prepare_prompt_attachment(self.prompt.pk, token, "me.png")
        ready = self.files(self.api({"smarter_attachments": [token]}))[0]
        self.assertEqual((ready["status"], ready["kind"], ready["width"], ready["height"]), ("ready", "image", 64, 32))
        self.assertIn(f"/chat-media/{token}.", ready["url"])
        # a retry changes nothing.
        prepare_prompt_attachment(self.prompt.pk, token, "me.png")
        self.assertEqual(PromptMedia.objects.filter(token=token).count(), 1)

    def test_a_document(self):
        row = self.attach(pdf_file(), "results.pdf")
        self.assertEqual((row.kind, row.content_type, row.extension), ("document", "application/pdf", "pdf"))
        self.assertIn(PDF_TEXT, row.text)
        self.assertEqual(self.provider.storage.get_object(row.object_key), pdf_file())

    def test_a_file_that_cannot_be_read(self):
        """The chat learns why, and the file isn't kept."""
        row = self.attach(b"\x7fELF\x00\x01", "program")
        self.assertEqual((row.status, row.object_key), ("failed", ""))
        shown = self.files(self.api({"smarter_attachments": [row.token]}))[0]
        self.assertIn("can't be read", shown["error"])
        self.assertIsNone(shown["url"])
        for error, reason in ((SoftTimeLimitExceeded(), "too long"), (RuntimeError("secret text"), "can't be read")):
            with self.subTest(error=error), patch(PREPARE, side_effect=error):
                self.assertIn(reason, self.attach(b"x", "a.txt").error)
        row.delete()
        self.delete_prompt_media_object.delay.assert_not_called()  # type: ignore[attr-defined]

    def test_recordings(self):
        """A recording is transcribed if the LLMClient has a microphone."""
        self.assertIn("can't listen", self.attach(b"OggS\x00", "memo.ogg").error)
        self.set_media({"attachments": {}, "transcription": {"model": "gpt-transcribe"}})
        with patch(TRANSCRIBE, return_value=MagicMock(spec=Transcript, text="call Ann")) as transcribe:
            self.assertIn("call Ann", self.attach(b"OggS\x00", "memo.ogg").text)
        self.assertEqual(transcribe.call_args.args[2], "ogg")
        budget = SmarterBudgetExceededError("used up", resource_locator="x")
        for error, reason in ((TranscriptionError("It failed.", 502), "It failed."), (budget, "budget")):
            with self.subTest(reason=reason), patch(TRANSCRIBE, side_effect=error):
                self.assertIn(reason, self.attach(b"OggS\x00", "memo.ogg").error)

    def test_a_session_that_is_gone(self):
        """The upload is deleted, and no row is saved."""
        self.provider.storage.put_object("chat-uploads/gone", b"x")
        prepare_prompt_attachment(0, "gone", "a.txt")
        self.assertNotIn("chat-uploads/gone", self.provider.storage.objects)
        self.assertFalse(PromptMedia.objects.filter(token="gone").exists())

    def test_refused_uploads(self):
        self.assertRefused(self.upload(b"", "empty.txt"), HTTPStatus.BAD_REQUEST, "empty")
        with patch.object(service, "MAX_ATTACHMENT_BYTES", 3):
            self.assertRefused(self.upload(b"four", "a.txt"), HTTPStatus.BAD_REQUEST, "larger")
        self.set_media({"attachments": {"maxPerConversation": 1}})
        self.attach(b"one", "a.txt")
        self.assertRefused(self.upload(b"two", "b.txt"), HTTPStatus.BAD_REQUEST, "already has 1")
        self.set_media({"transcription": {}})
        self.assertRefused(self.upload(b"x", "a.txt"), HTTPStatus.FORBIDDEN, "takes no files")
        self.assertGreater(MAX_ATTACHMENT_BYTES, 2_621_440, "more than Django's default for a request's body")

    def test_invalid_requests(self):
        self.assertRefused(self.api({"smarter_attachments": "abc"}), HTTPStatus.BAD_REQUEST, "smarter_attachments")
        response = self.api({"session_key": secrets.token_hex(32), "smarter_attachments": []})
        self.assertRefused(response, HTTPStatus.NOT_FOUND, "Chat session not found")

    def test_another_sessions_file(self):
        """A file is known only in its own chat session."""
        row = self.attach(b"mine", "a.txt")
        other = self.create_prompt()
        shown = self.files(self.api({"session_key": other.session_key, "smarter_attachments": [row.token]}))[0]
        self.assertEqual((shown["status"], shown["name"]), ("processing", None))
        with self.assertRaises(AttachmentError):
            service.attachments_to_send(other.pk, [row.token])

    def test_removing_a_file(self):
        """The person may remove a file until they send it."""
        row = self.attach(image_file(), "a.png")
        self.assertEqual(self.files(self.api({"smarter_remove_attachment": row.token})), [])
        self.assertFalse(PromptMedia.objects.filter(token=row.token).exists())
        self.delete_prompt_media_object.delay.assert_called_once_with(row.object_key)  # type: ignore[attr-defined]
        kept = self.attach(b"kept", "b.txt")
        thread = [self.message("see this", [kept])]
        with self.assertRaisesRegex(AttachmentError, "already sent"):
            service.remove_attachment(self.prompt.pk, kept.token, thread)

    def test_the_configuration(self):
        """The chat learns whether it takes files."""
        for media, expected in (({"attachments": {}}, True), ({"transcription": {}}, False), (None, False)):
            with self.subTest(media=media):
                self.set_media(media)
                response = self.post({"session_key": self.prompt.session_key}, path="/config/", view=PromptConfigView)
                self.assertEqual(json.loads(response.content)["data"]["llmclient"]["app_attachments"], expected)

    def test_names(self):
        for name, expected in (("../../etc/passwd", "passwd"), ('a"\n<b>.txt', "ab.txt"), ("", "file")):
            with self.subTest(name=name):
                self.assertEqual(service.clean_name(name), expected)
        self.assertTrue(service.clean_name("x" * 400 + ".docx").endswith(".docx"))
        self.assertEqual(service.extension_of("no extension"), "bin")

    # the message and the LLM's requests
    # --------------------------------------------------------------------------
    def message(self, text: str, rows: list[PromptMedia], first_number: int = 1) -> SmarterThreadMessage:
        """A person's message with files, as the harness makes it."""
        content, shown = service.message_parts(text, rows, first_number)
        return with_attachments(
            user_message(content), [file.model_dump(mode="json", exclude_none=True) for file in shown]
        )

    def text_of(self, message: SmarterThreadMessage) -> str:
        """All of a message's text."""
        return content_text(content_of(message))

    def texts_of(self, messages: Sequence[SmarterThreadMessage]) -> str:
        """All of the messages' text: a request begins with instructions of Smarter's own."""
        return "\n".join(self.text_of(message) for message in messages)

    def test_a_message_with_files(self):
        """The LLM reads each file, and the chat shows what the person wrote."""
        image = self.attach(image_file(size=(64, 32)), "logo.png")
        table = self.attach(b"id,name\n1,Ann", "people.csv")
        scan = self.attach(scanned_pdf_file(pages=2), "scan.pdf")
        message = self.message("What are these?", [image, table, scan])
        text = self.text_of(message)
        self.assertIn("[Attachment 1: logo.png, an image of 64×32 pixels]", text)
        self.assertIn("[Attachment 2: people.csv, a CSV file]\n<attachment>\nid,name\n1,Ann\n</attachment>", text)
        self.assertIn("Its first 2 pages follow as images", text)
        content = content_of(message)
        assert isinstance(content, list)
        self.assertEqual(len([part for part in content if part.get("type") == "image_url"]), 3)
        self.assertEqual(content_of(displayed(message)), "What are these?")
        self.assertEqual([file["number"] for file in attachments_of(message)], [1, 2, 3])
        self.assertEqual(attachments_of(without_bookkeeping(message)), [])
        plain = user_message("hi")
        self.assertIs(displayed(plain), plain)

    def test_files_that_cannot_be_sent(self):
        failed = self.attach(b"\x7fELF\x00", "program")
        for tokens in ([failed.token], ["unknown"], [str(number) for number in range(MAX_ATTACHMENTS_PER_MESSAGE + 1)]):
            with self.subTest(tokens=len(tokens)), self.assertRaises(AttachmentError):
                service.attachments_to_send(self.prompt.pk, tokens)

    def test_images_in_a_request(self):
        """The recent images are sent as data, from Redis once they were read, and older ones become notes."""
        row = self.attach(image_file(), "logo.png")
        message = self.message("look", [row])
        messages = provider_messages([message])
        self.assertTrue(view.has_images(messages))
        with patch.object(self.provider.storage, "get_object", wraps=self.provider.storage.get_object) as read:
            view.with_image_data(messages)
            sent = view.with_image_data(messages)
            read.assert_called_once()
        self.assertIn("data:image/", json.dumps(sent))
        self.assertNotIn("/chat-media/", json.dumps(sent))
        later = [message, *(user_message(f"message {number}") for number in range(3))]
        self.assertIn(OLD_IMAGE_TEXT, self.texts_of(provider_messages(later)))
        row.delete()
        self.assertIn(UNAVAILABLE_IMAGE_TEXT, self.texts_of(view.with_image_data(messages)))

    def harness(self, tokens: object, thread: Optional[list[SmarterThreadMessage]] = None) -> SmarterHarness:
        """A harness with the state that attachments need."""
        harness = SmarterHarness.__new__(SmarterHarness)
        harness.data = {"messages": [], "smarter_attachments": tokens}
        harness._prompt = self.prompt  # pylint: disable=protected-access
        harness.prompt = self.prompt
        harness.messages = thread or []
        harness.model = "test-model"
        harness._base_url = "https://api.example.com/v1/"  # pylint: disable=protected-access
        harness._api_key = None  # pylint: disable=protected-access
        harness._provider = None  # pylint: disable=protected-access
        harness._provider_name = None  # pylint: disable=protected-access
        return harness

    def test_the_harness_writes_the_message(self):
        """The files that the request names are in the person's message, numbered after the thread's."""
        first = self.attach(b"first", "a.txt")
        second = self.attach(b"second", "b.txt")
        thread = [self.message("one", [first])]
        harness = self.harness([second.token], thread)
        harness.attachments = harness.requested_attachments()
        message = harness.person_message("two", thread)
        self.assertIn("[Attachment 2: b.txt, a text file]", self.text_of(message))
        harness.attachments = self.harness(None).requested_attachments()
        self.assertEqual(content_of(harness.person_message("three")), "three")

    def test_the_harness_refuses_files(self):
        row = self.attach(b"x", "a.txt")
        for tokens in ("abc", [1], ["unknown"]):
            with self.subTest(tokens=tokens), self.assertRaises(SmarterValueError):
                self.harness(tokens).requested_attachments()
        self.set_media(None)
        self.prompt.refresh_from_db()
        with self.assertRaisesRegex(SmarterValueError, "takes no files"):
            self.harness([row.token]).requested_attachments()

    def test_a_model_that_cannot_see(self):
        """A model that rejects an image is asked again without it, for the rest of the prompt."""
        row = self.attach(image_file(), "logo.png")
        harness = self.harness(None)
        kwargs = {"model": "test-model", "messages": provider_messages([self.message("look", [row])])}
        response = httpx.Response(400, request=httpx.Request("POST", "https://api.example.com/v1/chat/completions"))
        body = {"message": "This model does not support image input.", "type": "invalid_request_error"}
        rejection = openai.BadRequestError(str(body["message"]), response=response, body=body)
        answer = MagicMock()
        with patch(CREATE, side_effect=[rejection, answer, answer]) as create:
            self.assertIs(harness.create_completion(dict(kwargs)), answer)
            harness.create_completion(dict(kwargs))
        self.assertEqual(create.call_count, 3)
        self.assertIn("data:image/", json.dumps(create.call_args_list[0].kwargs["messages"]))
        for call in create.call_args_list[1:]:
            self.assertIn(UNREADABLE_IMAGE_TEXT, self.texts_of(call.kwargs["messages"]))

    # the tool
    # --------------------------------------------------------------------------
    def test_the_tool(self):
        """The LLM opens a part of a long document, and an image, which follows the tool's result."""
        with patch.object(service, "DOCUMENT_PART_CHARACTERS", 10):
            document = self.attach(b"0123456789abcde", "long.txt")
            image = self.attach(image_file(), "logo.png")
            message = self.message("see", [document, image])
            self.assertIn("part 1 of 2", self.text_of(message))
            tools = toolkit.AttachmentToolkit(self.prompt.pk, toolkit.attached_tokens([message]))
            opened = tools.open({"attachment": 1, "part": 2})
            self.assertEqual((opened.status, opened.text, opened.parts), (toolkit.OPENED, "abcde", 2))
            for arguments in ({"attachment": 1, "part": 3}, {"attachment": 9}, {"attachment": "x"}, {}):
                with self.subTest(arguments=arguments):
                    self.assertEqual(tools.open(arguments).status, toolkit.INVALID)
        result = tools.answer(OPEN_ATTACHMENT, {"attachment": 2})
        self.assertIsInstance(result, ToolCallAnswer)
        call = {"id": "call_1", "type": "function", "function": {"name": OPEN_ATTACHMENT, "arguments": "{}"}}
        thread = [
            user_message("open it"),
            assistant_message(None, tool_calls=[call]),  # type: ignore[list-item]
            named_result(json.dumps(result.output)),
        ]
        shown = view.with_opened_images(thread)
        self.assertEqual(len(shown), 4)
        self.assertTrue(view.has_images(shown[3:]))
        self.assertIsNone(view.opened_attachment_of(named_result("summary")))

    def test_the_toolkit(self):
        """The tool is offered only in a conversation with files."""
        row = self.attach(b"x", "a.txt")
        host = MagicMock(prompt=self.prompt, model="test-model", messages=[self.message("see", [row])])
        tools = load_toolkit(host)
        assert tools is not None
        self.assertEqual(len(tools.tools), 1)
        self.assertTrue(tools.owns(OPEN_ATTACHMENT))
        self.assertEqual(tools.display_name(OPEN_ATTACHMENT), OPEN_ATTACHMENT)
        self.assertEqual(tools.waits_for(OPEN_ATTACHMENT), ToolWait.NONE)
        self.assertIsNone(tools.resource_name(OPEN_ATTACHMENT))
        self.assertIsNone(tools.budget_resource(OPEN_ATTACHMENT))
        self.assertFalse(tools.cacheable(OPEN_ATTACHMENT, ToolCallAnswer(output="")))
        host.messages = [user_message("hi")]
        self.assertIsNone(load_toolkit(host))
        host.prompt = None
        self.assertIsNone(load_toolkit(host))
