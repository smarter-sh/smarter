"""
Test :mod:`smarter.apps.core.infrastructure.services.slack`.

Nothing is posted to Slack: the Web API service's ``requests.post`` is a mock, and the other tests use the in-memory
Slack service.
"""

from unittest.mock import MagicMock, patch

import requests
from pydantic import SecretStr

from smarter.apps.core.infrastructure.exceptions import SlackServiceError
from smarter.apps.core.infrastructure.services import (
    InMemorySlackService,
    SlackMessage,
    SlackWebApiService,
    configure_slack,
    get_slack,
    infrastructure,
)
from smarter.apps.core.infrastructure.services.slack import SlackApiResponse
from smarter.lib import json

from .base import InfrastructureTestBase

MODULE = "smarter.apps.core.infrastructure.services.slack"
TOKEN = "xoxb-test-token-not-real"
UPLOAD_URL = "https://files.slack.com/upload/v1/abc"


def slack_settings(token=SecretStr(TOKEN)) -> MagicMock:
    """
    Return fake settings that contain a Slack bot token.

    :param token: The token, or None if Slack is not configured.
    :returns: The settings.
    """
    return MagicMock(subsystem_slack_bot_token=token)


def response(body=None, status_code: int = 200) -> MagicMock:
    """
    Return a fake ``requests.Response``.

    :param body: The decoded JSON, or an exception for ``json()`` to raise.
    :param status_code: The HTTP status.
    :returns: The response.
    """
    fake = MagicMock(status_code=status_code)
    if isinstance(body, Exception):
        fake.json.side_effect = body
    else:
        fake.json.return_value = body
    return fake


class TestConfigureSlack(InfrastructureTestBase):
    """
    Test which Slack service the platform uses, and how a test replaces it.

    By default the service uses Slack's Web API, and is created once. ``configure_slack()`` installs another service,
    which the platform then uses through ``infrastructure.slack``.
    """

    def test_default_is_web_api(self):
        configure_slack(None)
        self.assertIsInstance(get_slack(), SlackWebApiService)
        self.assertIs(get_slack(), get_slack())
        self.assertEqual(str(get_slack()), "slack.slack")

    def test_configured(self):
        slack = InMemorySlackService()
        configure_slack(lambda: slack)
        self.assertIs(infrastructure.slack, slack)


class TestInMemorySlackService(InfrastructureTestBase):
    """
    Test how messages and files are posted to Slack, with the service that keeps them in memory.

    Like email, Slack never breaks its caller: a failed message returns None and a failed upload returns False, and the
    log contains the reason, e.g. a scope that the bot lacks. Only a request to exit the process is raised. The tests
    examine the service's ``messages`` and ``files``, and simulate Slack's errors with its ``errors``, or by patching
    its requests.
    """

    def setUp(self):
        super().setUp()
        self.slack = InMemorySlackService()

    def test_post_message(self):
        message = self.slack.post_message("smarter", "*hello*")
        self.assertEqual(message, SlackMessage(channel_id="CSMARTER", ts="1700000000.000001"))
        assert message is not None
        reply = self.slack.post_message(message.channel_id, "reply", thread_ts=message.ts)
        assert reply is not None
        self.assertEqual(reply.channel_id, "CSMARTER")
        self.assertEqual([m.text for m in self.slack.messages], ["*hello*", "reply"])
        self.assertIsNone(self.slack.messages[0].thread_ts)
        self.assertEqual(self.slack.messages[1].thread_ts, message.ts)

    def test_upload_file(self):
        self.assertTrue(
            self.slack.upload_file("CSMARTER", "job.txt", b"log\n", thread_ts="1.2", initial_comment="The log")
        )
        uploaded = self.slack.files[0]
        self.assertEqual(
            (uploaded.channel_id, uploaded.filename, uploaded.title, uploaded.content),
            ("CSMARTER", "job.txt", "job.txt", b"log\n"),
        )
        self.assertEqual((uploaded.thread_ts, uploaded.initial_comment), ("1.2", "The log"))
        self.assertTrue(self.slack.upload_file("CSMARTER", "job.txt", b"log", title="The job's log"))
        self.assertEqual(self.slack.files[1].title, "The job's log")
        self.assertIsNone(self.slack.files[1].thread_ts)

    def test_not_ready(self):
        slack = InMemorySlackService(ready=False)
        with patch(f"{MODULE}.logger") as logger:
            self.assertIsNone(slack.post_message("smarter", "hello"))
            self.assertFalse(slack.upload_file("CSMARTER", "job.txt", b"log"))
        self.assertEqual(logger.warning.call_count, 2)
        self.assertEqual((slack.messages, slack.files), ([], []))

    def test_post_failure_is_not_raised(self):
        self.slack.errors["chat.postMessage"] = "not_in_channel"
        with patch(f"{MODULE}.logger") as logger:
            self.assertIsNone(self.slack.post_message("smarter", "hello"))
        self.assertIn("not_in_channel", str(logger.error.call_args))

    def test_upload_failure_is_not_raised(self):
        """If the bot may not upload files, the logged error names the missing scope, ``files:write``."""
        error = SlackApiResponse(ok=False, error="missing_scope", needed="files:write")
        with patch.object(self.slack, "_api", return_value=error), patch(f"{MODULE}.logger") as logger:
            self.assertFalse(self.slack.upload_file("CSMARTER", "job.txt", b"log"))
        self.assertIn("missing_scope (the bot needs the scope files:write)", str(logger.error.call_args))
        self.assertEqual(self.slack.files, [])

    def test_complete_failure_is_not_raised(self):
        self.slack.errors["files.completeUploadExternal"] = "channel_not_found"
        self.assertFalse(self.slack.upload_file("CNOPE", "job.txt", b"log"))
        self.assertEqual(self.slack.files, [])

    def test_missing_response_fields(self):
        """A response that lacks a required field is a failure."""
        with patch.object(self.slack, "_api", return_value=MagicMock(ok=True, channel=None, ts=None)):
            self.assertIsNone(self.slack.post_message("smarter", "hello"))
        with patch.object(self.slack, "_api", return_value=MagicMock(ok=True, upload_url=None, file_id=None)):
            self.assertFalse(self.slack.upload_file("CSMARTER", "job.txt", b"log"))

    def test_unknown_method_and_upload(self):
        # pylint: disable=protected-access
        self.assertEqual(self.slack._api("users.list", {}).error, "unknown_method")
        self.assertEqual(self.slack._api("files.completeUploadExternal", {"files": []}).error, "invalid_arguments")
        self.assertEqual(
            self.slack._api("files.completeUploadExternal", {"files": [{"id": "F1", "title": "x"}]}).error,
            "file_not_found",
        )
        with patch(f"{MODULE}.logger"):
            with patch.object(self.slack, "_upload", side_effect=ValueError("boom")):
                self.assertFalse(self.slack.upload_file("CSMARTER", "job.txt", b"log"))
        with self.assertRaises(SlackServiceError):
            self.slack._upload("https://files.slack.com/upload/v1/F99", b"log")

    def test_system_exit_is_raised(self):
        with patch.object(self.slack, "_api", side_effect=SystemExit):
            with self.assertRaises(SystemExit):
                self.slack.post_message("smarter", "hello")
            with self.assertRaises(SystemExit):
                self.slack.upload_file("CSMARTER", "job.txt", b"log")


class TestSlackWebApiService(InfrastructureTestBase):
    """
    Test the requests with which the platform posts messages and files to Slack's Web API.

    The bot's token is sent only to the API, and never logged. A file is uploaded to a URL that Slack provides, which is
    refused unless it is an HTTPS URL of ``slack.com``. Failures of the network, HTTP errors and errors of Slack are
    logged, and not raised. ``setUp()`` replaces ``requests.post`` with a mock, ``self.post``, and patches the settings
    with a token.
    """

    def setUp(self):
        super().setUp()
        self.slack = SlackWebApiService(allow_in_tests=True)
        settings = patch(f"{MODULE}.smarter_settings", slack_settings())
        settings.start()
        self.addCleanup(settings.stop)
        post = patch(f"{MODULE}.requests.post")
        self.post = post.start()
        self.addCleanup(post.stop)

    def test_ready(self):
        self.assertTrue(self.slack.ready)
        self.assertFalse(SlackWebApiService().ready, "never ready in the unit tests")
        with patch(f"{MODULE}.smarter_settings", slack_settings(token=None)):
            self.assertFalse(self.slack.ready)

    def test_post_message(self):
        self.post.return_value = response({"ok": True, "channel": "C0123", "ts": "1.000100", "message": {}})
        message = self.slack.post_message("smarter", "*Done* &amp;", thread_ts="1.000001")
        self.assertEqual(message, SlackMessage(channel_id="C0123", ts="1.000100"))
        call = self.post.call_args
        self.assertEqual(call.args[0], "https://slack.com/api/chat.postMessage")
        self.assertEqual(call.kwargs["headers"]["Authorization"], f"Bearer {TOKEN}")
        self.assertEqual(call.kwargs["headers"]["Content-Type"], "application/json; charset=utf-8")
        self.assertFalse(call.kwargs["allow_redirects"])
        self.assertEqual(
            json.loads(call.kwargs["data"]),
            {
                "channel": "smarter",
                "text": "*Done* &amp;",
                "mrkdwn": True,
                "unfurl_links": False,
                "unfurl_media": False,
                "thread_ts": "1.000001",
            },
        )

    def test_upload_file(self):
        """An upload takes three requests: one for the upload URL, one with the file, and one to complete it."""
        self.post.side_effect = [
            response({"ok": True, "upload_url": UPLOAD_URL, "file_id": "F0123"}),
            response(None),
            response({"ok": True, "files": [{"id": "F0123"}]}),
        ]
        self.assertTrue(self.slack.upload_file("C0123", "job.txt", b"log\n", thread_ts="1.000100"))
        get_url, upload, complete = self.post.call_args_list
        self.assertEqual(get_url.args[0], "https://slack.com/api/files.getUploadURLExternal")
        self.assertEqual(get_url.kwargs["data"], {"filename": "job.txt", "length": 4})
        self.assertNotIn("Content-Type", get_url.kwargs["headers"])
        self.assertEqual(upload.args[0], UPLOAD_URL)
        self.assertEqual(upload.kwargs["data"], b"log\n")
        self.assertNotIn("Authorization", upload.kwargs["headers"], "the token is sent only to slack.com/api")
        self.assertEqual(complete.args[0], "https://slack.com/api/files.completeUploadExternal")
        self.assertEqual(
            json.loads(complete.kwargs["data"]),
            {"files": [{"id": "F0123", "title": "job.txt"}], "channel_id": "C0123", "thread_ts": "1.000100"},
        )

    def test_upload_url_must_be_slack(self):
        for url in ("http://files.slack.com/upload", "https://example.com/upload", "https://evilslack.com/upload"):
            with self.subTest(url=url):
                self.post.reset_mock()
                self.post.side_effect = [response({"ok": True, "upload_url": url, "file_id": "F0123"})]
                with patch(f"{MODULE}.logger") as logger:
                    self.assertFalse(self.slack.upload_file("C0123", "job.txt", b"log"))
                self.assertEqual(self.post.call_count, 1)
                self.assertIn("is not a slack.com https url", str(logger.error.call_args))

    def test_upload_failures(self):
        for side_effect, error in (
            (requests.exceptions.ConnectionError("down"), "could not reach Slack: ConnectionError"),
            (response(None, status_code=500), "failed with HTTP 500"),
        ):
            with self.subTest(error=error):
                self.post.side_effect = [
                    response({"ok": True, "upload_url": UPLOAD_URL, "file_id": "F0123"}),
                    side_effect,
                ]
                with patch(f"{MODULE}.logger") as logger:
                    self.assertFalse(self.slack.upload_file("C0123", "job.txt", b"log"))
                self.assertIn(error, str(logger.error.call_args))

    def test_api_failures(self):
        """Failures are logged without the token, and are never raised."""
        for side_effect, error in (
            (requests.exceptions.Timeout("slow"), "Slack could not be reached: Timeout"),
            (response({"ok": False}, status_code=429), "HTTP 429"),
            (response(ValueError("not json")), "not a Web API response"),
            (response({"ok": False, "error": "channel_not_found"}), "chat.postMessage failed: channel_not_found"),
            (response({"ok": False}), "unknown_error"),
        ):
            with self.subTest(error=error):
                self.post.side_effect = [side_effect]
                with patch(f"{MODULE}.logger") as logger:
                    self.assertIsNone(self.slack.post_message("smarter", "hello"))
                self.assertIn(error, str(logger.error.call_args))
                self.assertNotIn(TOKEN, str(logger.mock_calls))

    def test_token_removed(self):
        """A request is not sent if the token has been removed from the settings since the service was ready."""
        with patch(f"{MODULE}.smarter_settings", slack_settings(token=None)):
            with patch.object(SlackWebApiService, "ready", True):
                with patch(f"{MODULE}.logger") as logger:
                    self.assertIsNone(self.slack.post_message("smarter", "hello"))
        self.assertIn("slack_bot_token is not configured", str(logger.error.call_args))
        self.post.assert_not_called()


class TestReadingAChannel(InfrastructureTestBase):
    """
    Test how the platform reads a Slack channel, with the service that keeps its messages in memory.

    The dashboard shows the latest messages of a channel, with links to them. Unlike posting, reading raises an
    exception if it fails, so that the dashboard's cache never stores a failure as a result.
    """

    def setUp(self):
        super().setUp()
        self.slack = InMemorySlackService()

    def test_find_channel_id(self):
        """A channel's name is converted to its id, and an id is returned unchanged, without a request."""
        self.slack.post_message("smarter", "hello")
        self.assertEqual(self.slack.find_channel_id("smarter"), "CSMARTER")
        self.slack.errors["conversations.list"] = "should_not_be_called"
        self.assertEqual(self.slack.find_channel_id("C0123456789"), "C0123456789")

    def test_find_channel_id_failures(self):
        """An unknown channel, a missing scope and a service that is not ready each raise an exception."""
        with self.assertRaisesRegex(SlackServiceError, "no public channel is named general"):
            self.slack.find_channel_id("general")
        self.slack.errors["conversations.list"] = "missing_scope"
        with self.assertRaisesRegex(SlackServiceError, "conversations.list failed: missing_scope"):
            self.slack.find_channel_id("smarter")
        slack = InMemorySlackService(ready=False)
        for read in (
            lambda: slack.find_channel_id("smarter"),
            lambda: slack.channel_history("CSMARTER", 4),
            lambda: slack.permalink("CSMARTER", "1.2"),
        ):
            with self.assertRaisesRegex(SlackServiceError, "is not configured"):
                read()

    def test_channel_history(self):
        """The history contains the newest messages first, up to the limit, without replies in threads."""
        first = self.slack.post_message("smarter", "first")
        assert first is not None
        self.slack.post_message("smarter", "a reply", thread_ts=first.ts)
        self.slack.post_message("general", "elsewhere")
        self.slack.post_message("smarter", "second")
        self.slack.post_message("smarter", "third")
        history = self.slack.channel_history("CSMARTER", 2)
        self.assertEqual([message.text for message in history], ["third", "second"])
        self.assertIsNone(history[0].subtype)

    def test_permalink(self):
        url = self.slack.permalink("CSMARTER", "1700000000.000100")
        self.assertEqual(url, "https://example.slack.com/archives/CSMARTER/p1700000000000100")
        with patch.object(self.slack, "_api", return_value=SlackApiResponse(ok=True)):
            with self.assertRaisesRegex(SlackServiceError, "returned no permalink"):
                self.slack.permalink("CSMARTER", "1.2")


class TestSlackWebApiServiceReading(InfrastructureTestBase):
    """
    Test the requests with which the platform reads a channel from Slack's Web API.

    These methods of the API require form-encoded arguments, and return a long list of channels in pages. Only the
    fields that the platform needs are kept from each message. ``setUp()`` replaces ``requests.post`` with a mock,
    ``self.post``, and patches the settings with a token.
    """

    def setUp(self):
        super().setUp()
        self.slack = SlackWebApiService(allow_in_tests=True)
        settings = patch(f"{MODULE}.smarter_settings", slack_settings())
        settings.start()
        self.addCleanup(settings.stop)
        post = patch(f"{MODULE}.requests.post")
        self.post = post.start()
        self.addCleanup(post.stop)

    def test_find_channel_id_pages(self):
        """The channels are read one page at a time, each with the cursor from the previous page."""
        self.post.side_effect = [
            response(
                {
                    "ok": True,
                    "channels": [{"id": "C0000000001", "name": "general", "is_archived": False}],
                    "response_metadata": {"next_cursor": "dGVhbTpDMDYx"},
                }
            ),
            response(
                {
                    "ok": True,
                    "channels": [{"id": "C0000000002", "name": "smarter"}],
                    "response_metadata": {"next_cursor": ""},
                }
            ),
        ]
        self.assertEqual(self.slack.find_channel_id("smarter"), "C0000000002")
        first, second = self.post.call_args_list
        self.assertEqual(first.args[0], "https://slack.com/api/conversations.list")
        self.assertEqual(first.kwargs["data"], {"types": "public_channel", "exclude_archived": "true", "limit": 200})
        self.assertNotIn("Content-Type", first.kwargs["headers"], "form-encoded")
        self.assertEqual(second.kwargs["data"]["cursor"], "dGVhbTpDMDYx")

    def test_find_channel_id_last_page(self):
        """An exception is raised if the last page, which has no cursor, does not contain the channel."""
        self.post.side_effect = [response({"ok": True, "channels": [{"id": "C0000000001", "name": "general"}]})]
        with self.assertRaisesRegex(SlackServiceError, "no public channel is named smarter"):
            self.slack.find_channel_id("smarter")

    def test_channel_history(self):
        """Each message keeps its time, text and subtype, but not its author."""
        self.post.side_effect = [
            response(
                {
                    "ok": True,
                    "messages": [
                        {"type": "message", "ts": "1.000200", "text": "*Deployed*", "user": "U0123", "blocks": []},
                        {"type": "message", "subtype": "channel_join", "ts": "1.000100", "text": "joined"},
                    ],
                    "has_more": True,
                }
            )
        ]
        history = self.slack.channel_history("C0123456789", 12)
        self.assertEqual(
            [(m.ts, m.text, m.subtype) for m in history],
            [("1.000200", "*Deployed*", None), ("1.000100", "joined", "channel_join")],
        )
        self.assertFalse(hasattr(history[0], "user"))
        call = self.post.call_args
        self.assertEqual(call.args[0], "https://slack.com/api/conversations.history")
        self.assertEqual(call.kwargs["data"], {"channel": "C0123456789", "limit": 12})

    def test_channel_history_missing_scope(self):
        self.post.side_effect = [response({"ok": False, "error": "missing_scope", "needed": "channels:history"})]
        with self.assertRaisesRegex(SlackServiceError, "the bot needs the scope channels:history"):
            self.slack.channel_history("C0123456789", 12)

    def test_permalink(self):
        url = "https://example.slack.com/archives/C0123456789/p1000200"
        self.post.side_effect = [response({"ok": True, "channel": "C0123456789", "permalink": url})]
        self.assertEqual(self.slack.permalink("C0123456789", "1.000200"), url)
        self.assertEqual(self.post.call_args.kwargs["data"], {"channel": "C0123456789", "message_ts": "1.000200"})
