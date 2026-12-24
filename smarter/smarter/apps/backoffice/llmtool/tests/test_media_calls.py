"""Test the calls to a Provider that make an image or a recording."""

import base64
from unittest.mock import MagicMock

from openai.types import ImagesResponse
from openai.types.audio import Transcription
from openai.types.chat import ChatCompletion

from smarter.apps.backoffice.llmtool.media.calls import (
    SPEECH_INSTRUCTIONS,
    MediaCallError,
    SourceImage,
    create_image,
    edit_image,
    image_of,
    speak,
    transcribe,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.media import (
    SAMLLMClientSpecConfigMediaImages,
    SAMLLMClientSpecConfigMediaSpeech,
    SAMLLMClientSpecConfigMediaTranscription,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

IMAGES = SAMLLMClientSpecConfigMediaImages(model="gpt-image-2", size="1536x1024", quality="high")
SPEECH = SAMLLMClientSpecConfigMediaSpeech(model="gpt-audio-mini", voice="verse")
TRANSCRIPTION = SAMLLMClientSpecConfigMediaTranscription(model="gpt-transcribe")


def completion(audio: object) -> ChatCompletion:
    """A chat completion whose message has this audio, and no usage."""
    message = {"role": "assistant", "content": None, "audio": audio}
    return ChatCompletion.model_validate(
        {
            "id": "c1",
            "object": "chat.completion",
            "created": 1,
            "model": "gpt-audio-mini",
            "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
        }
    )


class TestMediaCalls(SmarterTestBase):
    """Test each call's request, and how its answer is read."""

    def test_image_of(self):
        """An image without usage has no tokens; an answer without an image is an error."""
        encoded = base64.b64encode(b"png").decode()
        made = image_of(ImagesResponse.model_validate({"created": 1, "data": [{"b64_json": encoded}]}))
        self.assertEqual((made.content, made.extension, made.total_tokens), (b"png", "png", 0))
        with self.assertRaises(MediaCallError):
            image_of(ImagesResponse.model_validate({"created": 1, "data": []}))
        with self.assertRaises(MediaCallError):
            image_of(ImagesResponse.model_validate({"created": 1, "data": [{"url": "https://example.com/x.png"}]}))

    def test_create_and_edit_send_the_manifests_settings(self):
        client = MagicMock()
        encoded = base64.b64encode(b"png").decode()
        client.images.generate.return_value = ImagesResponse.model_validate(
            {"created": 1, "data": [{"b64_json": encoded}]}
        )
        client.images.edit.return_value = client.images.generate.return_value
        create_image(client, IMAGES, "a cat")
        kwargs = client.images.generate.call_args.kwargs
        self.assertEqual(
            (kwargs["size"], kwargs["quality"], kwargs["output_format"], kwargs["n"]), ("1536x1024", "high", "png", 1)
        )
        source = SourceImage(content=b"jpeg", content_type="image/jpeg", extension="jpg")
        edit_image(client, IMAGES, source, "a hat")
        kwargs = client.images.edit.call_args.kwargs
        self.assertEqual(kwargs["image"], ("image.jpg", b"jpeg", "image/jpeg"))
        self.assertEqual(kwargs["size"], "1536x1024")

    def test_speak(self):
        """The model is told to read the text, in the manifest's voice; an answer without audio is an error."""
        client = MagicMock()
        audio = {"id": "a", "data": base64.b64encode(b"mp3").decode(), "expires_at": 1, "transcript": "x"}
        client.chat.completions.create.return_value = completion(audio)
        made = speak(client, SPEECH, "Hello")
        self.assertEqual(
            (made.content, made.content_type, made.extension, made.total_tokens), (b"mp3", "audio/mpeg", "mp3", 0)
        )
        kwargs = client.chat.completions.create.call_args.kwargs
        self.assertEqual(kwargs["messages"][0]["content"], SPEECH_INSTRUCTIONS)
        self.assertEqual(kwargs["audio"]["voice"], "verse")
        client.chat.completions.create.return_value = completion(None)
        with self.assertRaises(MediaCallError):
            speak(client, SPEECH, "Hello")
        no_choices = completion(None).model_copy(update={"choices": []})
        client.chat.completions.create.return_value = no_choices
        with self.assertRaises(MediaCallError):
            speak(client, SPEECH, "Hello")

    def test_transcribe(self):
        """A recording is uploaded under a name with its format; its usage is read in tokens, or in seconds."""
        client = MagicMock()
        cases = (
            ({"type": "duration", "seconds": 4.5}, (0, 0, 0, 4.5)),
            (
                {"type": "tokens", "input_tokens": 30, "output_tokens": 8, "total_tokens": 38},
                (30, 8, 38, 0.0),
            ),
            (None, (0, 0, 0, 0.0)),
        )
        for usage, expected in cases:
            with self.subTest(usage=usage):
                client.audio.transcriptions.create.return_value = Transcription.model_validate(
                    {"text": " hello there ", "usage": usage}
                )
                transcript = transcribe(client, TRANSCRIPTION, b"recording", "webm")
                self.assertEqual(transcript.text, "hello there")
                used = (
                    transcript.prompt_tokens,
                    transcript.completion_tokens,
                    transcript.total_tokens,
                    transcript.seconds,
                )
                self.assertEqual(used, expected)
        kwargs = client.audio.transcriptions.create.call_args.kwargs
        self.assertEqual(kwargs["model"], "gpt-transcribe")
        self.assertEqual(kwargs["file"], ("recording.webm", b"recording"))
