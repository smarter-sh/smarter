"""
Test the transcription api: a recording from Smarter Chat's microphone, turned into text.

See :mod:`smarter.apps.backoffice.prompt.views.detailviews.prompt_transcription_view`.
"""

import base64
import secrets
from http import HTTPStatus
from typing import Optional
from unittest.mock import MagicMock, patch

import openai
from django.http import HttpResponse
from django.test import Client
from openai.types.audio import Transcription

from smarter.apps.backoffice.llmtool.media.transcription import (
    MAX_RECORDING_BYTES,
    TranscriptionError,
)
from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiErrorResponse,
    PromptChatApiTranscriptionResponse,
)
from smarter.apps.backoffice.prompt.views.detailviews import (
    PromptConfigView,
    PromptTranscriptionView,
)
from smarter.apps.backoffice.prompt.views.detailviews.prompt_transcription_view import (
    chat_api_error,
)
from smarter.apps.core.account.models.budget import SmarterBudgetExceededError
from smarter.apps.frontoffice.llmclient.api.v1.urls import LLMClientApiV1ReverseViews
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import json
from smarter.lib.django.shortcuts import reverse
from smarter.lib.typing import SmarterDictType

from .test_prompt_feedback_view import FeedbackViewTestBase

TRANSCRIPTION = "smarter.apps.backoffice.llmtool.media.transcription"
"""The transcription module, whose imports the tests patch."""

CHARGES = "smarter.apps.backoffice.llmtool.media.charges"
"""The module that journals and charges the call, whose imports the tests patch."""

RECORDING = b"\x1aE\xdf\xa3 a short recording"
"""A recording's bytes: the transcription model is a fake, so any bytes do."""


class TestPromptTranscriptionView(FeedbackViewTestBase):
    """Test the transcription api, as the deployed chat and the workbench call it."""

    def setUp(self):
        super().setUp()
        self.set_media({"transcription": {"model": "gpt-transcribe"}})
        self.client_mock = MagicMock()
        self.client_mock.audio.transcriptions.create.return_value = Transcription.model_validate(
            {"text": "hello there", "usage": {"type": "duration", "seconds": 2.0}}
        )
        self.patches: dict[str, MagicMock] = {}
        for module, name, value in (
            (TRANSCRIPTION, "media_client", self.client_mock),
            (CHARGES, "journal_model_call", "journal-key"),
            (CHARGES, "charge_model_call", None),
        ):
            patcher = patch(f"{module}.{name}", return_value=value)
            self.patches[name] = patcher.start()
            self.addCleanup(patcher.stop)

    def set_media(self, media: Optional[SmarterDictType]) -> None:
        """Set the LLMClient's spec.config.media."""
        LLMClient.objects.filter(pk=self.llmclient.pk).update(media=media)
        self.llmclient.refresh_from_db()

    def recording(self, content: bytes = RECORDING, file_format: str = "webm") -> SmarterDictType:
        """The api's request body, in the test's session."""
        data = base64.b64encode(content).decode("ascii")
        return {
            "session_key": self.prompt.session_key,
            "smarter_transcription": {"format": file_format, "data": data},
        }

    def transcribe(self, body: SmarterDictType) -> HttpResponse:
        """POST a recording to the deployed LLMClient's host."""
        return self.post(body, path="/transcription/", view=PromptTranscriptionView)

    def assertTranscriptionError(self, response: HttpResponse, status: int, text: str) -> None:
        """The response is the chat contract's error, with this status and text, and nothing was charged."""
        self.assertEqual(response.status_code, status, response.content[:500])
        error = PromptChatApiErrorResponse.model_validate(json.loads(response.content)).error
        self.assertIn(text, error.description)
        self.patches["charge_model_call"].assert_not_called()

    def test_a_recording_is_transcribed_and_charged(self):
        response = self.transcribe(self.recording())
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        payload = json.loads(response.content)
        PromptChatApiTranscriptionResponse.model_validate(payload)
        self.assertEqual(payload["data"], {"smarter_transcription": {"text": "hello there"}})
        upload = self.client_mock.audio.transcriptions.create.call_args.kwargs["file"]
        self.assertEqual(upload, ("recording.webm", RECORDING))
        journal = self.patches["journal_model_call"].call_args.kwargs
        self.assertEqual(journal["resource_locator"], self.llmclient.record_locator)
        self.assertEqual(journal["request"]["media"], "transcription")
        self.assertEqual(journal["request"]["seconds"], 2.0)
        charged = self.patches["charge_model_call"].call_args.args[0]
        self.assertEqual(
            charged[:3], [self.llmclient.record_locator, self.user_profile.record_locator, self.account.record_locator]
        )

    def test_an_llmclient_without_a_microphone(self):
        for media in (None, {"images": {"model": "gpt-image-2"}}):
            with self.subTest(media=media):
                self.set_media(media)
                self.assertTranscriptionError(self.transcribe(self.recording()), HTTPStatus.FORBIDDEN, "no microphone")

    def test_invalid_recordings(self):
        """The error names the field, and never repeats the recording."""
        body = self.recording(file_format="flac")
        response = self.transcribe(body)
        self.assertTranscriptionError(response, HTTPStatus.BAD_REQUEST, "Check: smarter_transcription.format")
        body = self.recording()
        body["smarter_transcription"]["data"] = "not base64!"
        self.assertTranscriptionError(self.transcribe(body), HTTPStatus.BAD_REQUEST, "not base64")
        self.assertTranscriptionError(self.transcribe(self.recording(b"")), HTTPStatus.BAD_REQUEST, "empty")
        too_long = self.recording(b"x" * (MAX_RECORDING_BYTES + 1))
        self.assertTranscriptionError(self.transcribe(too_long), HTTPStatus.BAD_REQUEST, "too long")

    def test_a_provider_that_fails(self):
        self.client_mock.audio.transcriptions.create.side_effect = openai.APIConnectionError(request=MagicMock())
        response = self.transcribe(self.recording())
        self.assertTranscriptionError(response, HTTPStatus.BAD_GATEWAY, "could not be transcribed")

    def test_an_unavailable_provider(self):
        self.set_media({"transcription": {"provider": "no_such_provider", "model": "gpt-transcribe"}})
        response = self.transcribe(self.recording())
        self.assertTranscriptionError(response, HTTPStatus.BAD_GATEWAY, "can't transcribe")

    def test_a_used_up_budget(self):
        error = SmarterBudgetExceededError("used up", resource_locator=self.llmclient.record_locator)
        with patch(f"{TRANSCRIPTION}.charge_authorization", side_effect=error):
            response = self.transcribe(self.recording())
        self.assertTranscriptionError(response, HTTPStatus.FORBIDDEN, "budget is used up")
        self.client_mock.audio.transcriptions.create.assert_not_called()

    def test_an_unknown_session(self):
        body = self.recording()
        body["session_key"] = secrets.token_hex(32)
        self.assertTranscriptionError(self.transcribe(body), HTTPStatus.NOT_FOUND, "Chat session not found")

    def api_url(self, by_id: bool) -> str:
        """The platform api's url."""
        name = LLMClientApiV1ReverseViews.transcription_view_by_hashed_id
        kwargs: SmarterDictType = {"hashed_id": self.llmclient.hashed_id}
        if by_id:
            name = LLMClientApiV1ReverseViews.transcription_view_by_id
            kwargs = {"llmclient_id": self.llmclient.pk}
        return reverse(f"{LLMClientApiV1ReverseViews.namespace}:{name}", kwargs=kwargs)

    def test_the_platform_api(self):
        """The workbench transcribes by the LLMClient's id or hashed id, and may not GET."""
        client = Client()
        client.force_login(self.admin_user)
        data = json.dumps(self.recording())
        for by_id in (False, True):
            with self.subTest(by_id=by_id):
                url = f"{self.api_url(by_id)}?session_key={self.prompt.session_key}"
                response = client.post(url, data=data, content_type="application/json")
                self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
                self.assertEqual(client.get(url).status_code, HTTPStatus.METHOD_NOT_ALLOWED)

    def test_the_configuration_shows_the_microphone(self):
        body = {"session_key": self.prompt.session_key}
        for media, expected in (({"transcription": {"model": "gpt-transcribe"}}, True), (None, False)):
            with self.subTest(media=media):
                self.set_media(media)
                data = json.loads(self.post(body, path="/config/", view=PromptConfigView).content)["data"]
                self.assertEqual(data["llmclient"]["app_microphone"], expected)

    def test_chat_api_error(self):
        """Each status of a transcription's error is the chat api's error of the same status."""
        for status in (HTTPStatus.BAD_REQUEST, HTTPStatus.FORBIDDEN, HTTPStatus.BAD_GATEWAY):
            with self.subTest(status=status):
                error = chat_api_error(TranscriptionError("nope", status.value))
                self.assertEqual(error.status, status.value)
                self.assertEqual(str(error), "nope")
