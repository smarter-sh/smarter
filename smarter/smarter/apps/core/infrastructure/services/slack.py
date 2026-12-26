"""
The Slack service: how Smarter posts to the chat channels where an organization's staff already work.

Many organizations coordinate their work in `Slack <https://slack.com/>`__, in channels such as ``#smarter``. Smarter
posts there what someone should see soon: the outcome of a deployment or a backup, or a message that a customer's
chatbot was asked to send. It also reads one channel, to show its latest messages on the web console's dashboard.

Smarter calls the `Slack Web API <https://docs.slack.dev/apis/web-api/>`__ as a bot, an automated member of the
workspace. The operator creates the bot as a Slack app, and gives its token to Smarter in
``SMARTER_SUBSYSTEM_SLACK_BOT_TOKEN``. Slack does not depend on a cloud, so one implementation serves every platform.

**What it provides**

- :class:`SlackService`: the operations, available as :data:`smarter.apps.core.infrastructure.services.infrastructure`
  ``.slack``.
- :class:`SlackWebApiService`: the implementation that calls Slack. :class:`InMemorySlackService` replaces it in the
  tests, installed with :func:`configure_slack`.
- :class:`SlackMessage`: identifies a message that was posted. :class:`SlackHistoryMessage`: a message that was read.

**How it works**

For example, a deployment's Job reports its outcome in ``#smarter``, and attaches its log:

.. code-block:: python

    from smarter.apps.core.infrastructure.services import infrastructure

    message = infrastructure.slack.post_message("smarter", "*Deployed* :white_check_mark:")
    if message:
        infrastructure.slack.upload_file(message.channel_id, "job.txt", log.encode("utf-8"), thread_ts=message.ts)

1. :meth:`SlackService.post_message` sends the text to Slack. It returns the channel's id and the message's timestamp,
   ``ts``, which together identify the message.
2. :meth:`SlackService.upload_file` uses both to place the file in the message's thread, so that a long log does not
   fill the channel.

**Rules**

- **Posting never breaks the caller.** A failure to post or upload is logged, and returned as None or False.
- **Reading raises an exception.** :meth:`SlackService.find_channel_id`, :meth:`SlackService.channel_history` and
  :meth:`SlackService.permalink` raise :class:`SlackServiceError`, so that a caller that caches the result, as the
  dashboard does (:mod:`smarter.apps.backoffice.console.dashboard.community.slack`), never caches a failure.
- **The bot needs permission.** It must be a member of the channel, and its token must have the scopes ``chat:write`` to
  post, ``files:write`` to upload, and ``channels:read`` and ``channels:history`` to read.
- **Slack is optional.** Without a token, nothing is posted, and a warning is logged.
"""

import re
from abc import abstractmethod
from dataclasses import dataclass
from typing import Callable, Optional, Union
from urllib.parse import urlparse

import requests
from pydantic import BaseModel, ConfigDict

from smarter.apps.core.infrastructure.const import InfrastructureServiceNames
from smarter.apps.core.infrastructure.exceptions import SlackServiceError
from smarter.common.conf import smarter_settings
from smarter.lib import json, logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.unittest import running_unit_tests

from .base import InfrastructureService

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.INFRASTRUCTURE_LOGGING])

SLACK_API_URL = "https://slack.com/api/"
"""The address of the Slack Web API, the only one to which the bot's token is sent."""

SLACK_UPLOAD_DOMAIN = "slack.com"
"""The domain of the upload urls that ``files.getUploadURLExternal`` returns, e.g. ``files.slack.com``."""

REQUEST_TIMEOUT = 30
"""The time to wait for Slack's answer to a request, in seconds."""

UPLOAD_TIMEOUT = 120
"""The time to wait for the upload of a file, in seconds."""

SlackPayloadType = dict[str, Union[str, int, bool, list[dict[str, str]]]]
"""The arguments of a Slack Web API method."""

CHANNEL_ID = re.compile(r"^[CG][A-Z0-9]{8,}$")
"""
The form of a Slack channel's id, e.g. ``C0123456789``.

A channel's name is always in lower case, so it never matches.
"""

CHANNELS_PER_PAGE = 200
"""The number of channels that :meth:`SlackService.find_channel_id` requests from ``conversations.list`` at a time."""

MAX_CHANNEL_PAGES = 20
"""
The maximum number of pages of channels that :meth:`SlackService.find_channel_id` reads.

Together with :data:`CHANNELS_PER_PAGE`, it limits the search to 4000 channels. A channel after those is not found.
"""


class SlackHistoryMessage(BaseModel):
    """
    A message that someone, or a bot, wrote in a Slack channel, as Slack returns it when the channel is read.

    The dashboard of the web console shows the latest messages of a channel. ``SlackService.channel_history()`` returns
    one instance for each. A message that Smarter itself has just posted is a ``SlackMessage`` instead.

    Slack returns much more about each message, including who wrote it and the reactions to it. Those fields are
    discarded, so the author's identity never enters the platform.

    **Fields**

    - ``ts``: the time at which the message was posted, in seconds since 1970, e.g. ``1700000000.000100``. No two
      messages of a channel have the same value, so Slack also uses it as the id of the message.
    - ``text``: the message, in ``mrkdwn``, Slack's own variant of Markdown.
    - ``subtype``: what produced the message, if it is not an ordinary one, e.g. ``channel_join`` when somebody joined
      the channel. It is None for a message that a person wrote.
    """

    model_config = ConfigDict(extra="ignore")

    ts: str
    """The message's timestamp, e.g. ``1700000000.000100``: its id in the channel, and when it was posted."""

    text: str = ""
    """The message, in Slack's ``mrkdwn``."""

    subtype: Optional[str] = None
    """What produced the message, e.g. ``channel_join`` or ``bot_message``, or None if a person wrote it."""


class SlackChannel(BaseModel):
    """
    A channel of the Slack workspace: a named conversation that its members read and write, e.g. ``#smarter``.

    People refer to a channel by its name, but most methods of Slack's API require its id.
    ``SlackService.find_channel_id()`` reads the list of the workspace's channels, one instance for each, to find the id
    that belongs to a name. All other properties of a channel, such as its topic, are discarded.

    **Fields**

    - ``id``: Slack's id of the channel, e.g. ``C0123456789``. It stays the same when the channel is renamed.
    - ``name``: the name, without the ``#``.
    """

    model_config = ConfigDict(extra="ignore")

    id: str
    """The channel's id, e.g. ``C0123456789``."""

    name: str = ""
    """The channel's name, without its ``#``, e.g. ``smarter``."""


class SlackResponseMetadata(BaseModel):
    """
    The part of a Slack response that says whether there are more results to read.

    Slack returns a long list, such as the channels of a workspace, one page at a time. Each page contains a cursor,
    which the request for the next page must send back.

    **Fields**

    - ``next_cursor``: the cursor of the next page. It is empty on the last page.
    """

    model_config = ConfigDict(extra="ignore")

    next_cursor: str = ""
    """The cursor of the next page, or empty on the last page."""


class SlackApiResponse(BaseModel):
    """
    Slack's answer to a request, with the fields that the service uses from any of the methods that it calls.

    Slack reports a failure in the body of the response, not with an HTTP status, so ``ok`` must be examined before the
    other fields. Every method returns ``ok``, and each returns other fields of its own. This model combines them, so a
    field that belongs to another method than the one that was called has its default value.

    **Fields**

    - ``ok``: whether the method succeeded.
    - ``error`` and ``needed``: the reason for a failure, e.g. ``not_in_channel``, and the scope that the bot lacks, if
      that is the reason.
    - ``channel`` and ``ts``: the message that ``chat.postMessage`` posted.
    - ``upload_url`` and ``file_id``: where ``files.getUploadURLExternal`` permits a file to be sent, and the id of the
      file.
    - ``messages``: the messages that ``conversations.history`` read, the newest first.
    - ``channels`` and ``response_metadata``: one page of the channels of ``conversations.list``, and the cursor of the
      next.
    - ``permalink``: the URL of a message, from ``chat.getPermalink``.

    Unknown fields are accepted and not used.
    """

    model_config = ConfigDict(extra="allow")

    ok: bool = False
    """Whether the method succeeded."""

    error: Optional[str] = None
    """Why it failed, e.g. ``channel_not_found``, ``not_in_channel`` or ``missing_scope``."""

    needed: Optional[str] = None
    """The scope that a ``missing_scope`` error needs, e.g. ``files:write``."""

    channel: Optional[str] = None
    """``chat.postMessage``: the id of the channel that the message was posted to."""

    ts: Optional[str] = None
    """``chat.postMessage``: the message's timestamp, which is its id in the channel."""

    upload_url: Optional[str] = None
    """``files.getUploadURLExternal``: where to send the file's contents."""

    file_id: Optional[str] = None
    """``files.getUploadURLExternal``: the id of the file, for ``files.completeUploadExternal``."""

    messages: list[SlackHistoryMessage] = []
    """``conversations.history``: the channel's messages, the newest first."""

    channels: list[SlackChannel] = []
    """``conversations.list``: a page of the workspace's channels."""

    response_metadata: Optional[SlackResponseMetadata] = None
    """``conversations.list``: the cursor of the next page."""

    permalink: Optional[str] = None
    """``chat.getPermalink``: the url of a message."""


@dataclass(frozen=True)
class SlackMessage:
    """
    A reference to a message that Smarter has posted, with which it can be replied to.

    It is comparable to a receipt: it does not contain the text, but only what identifies the message to Slack.
    :meth:`SlackService.post_message` returns one. Pass its values to :meth:`SlackService.upload_file` to attach a file,
    or to :meth:`SlackService.post_message` to post an answer in the message's thread.

    **Fields**

    - ``channel_id``: the id of the channel. An upload requires the id, even if the message was posted by the channel's
      name.
    - ``ts``: the timestamp, which is the id of the message within its channel. Pass it as ``thread_ts`` to reply.
    """

    channel_id: str
    """The channel's id, e.g. ``C0123456789``, which file uploads need."""

    ts: str
    """The message's timestamp, e.g. ``1700000000.000100``: its id, and the ``thread_ts`` of replies in its thread."""


class SlackService(InfrastructureService):
    """
    The platform's bot in an organization's Slack workspace, which posts messages and files and reads a channel.

    Three parts of Smarter use it, through :data:`smarter.apps.core.infrastructure.services.infrastructure` ``.slack``:

    - the ``email_job_log`` command posts the outcome of a deployment or a database backup, with the log;
    - a chatbot (LLMClient) posts a message, to one of the channels that the operator permits;
    - the dashboard of the web console shows the latest messages of a channel.

    :meth:`post_message` and :meth:`upload_file` write to Slack. A failure must not interrupt the work that they report
    on, so they log it and return None or False. :meth:`find_channel_id`, :meth:`channel_history` and :meth:`permalink`
    read from Slack, and raise :class:`SlackServiceError`.

    The operations are implemented here, once. A subclass implements only :attr:`ready` and two primitives, ``_api()``
    and ``_upload()``, which transfer the data: :class:`SlackWebApiService` to Slack, and :class:`InMemorySlackService`
    to memory.
    """

    service_name = InfrastructureServiceNames.SLACK
    error_class = SlackServiceError

    @abstractmethod
    def _api(self, method: str, payload: SlackPayloadType, form: bool = False) -> SlackApiResponse:
        """
        Call a method of the Slack Web API.

        :param method: The name of the method, e.g. ``chat.postMessage``.
        :param payload: The arguments of the method.
        :param form: True to send the arguments as a form instead of JSON. Some methods accept only a form, e.g.
            ``files.getUploadURLExternal``.
        :returns: Slack's response, whether or not the method succeeded.
        :raises SlackServiceError: If Slack cannot be reached, or returns something that is not a response of the Web
            API.
        """

    @abstractmethod
    def _upload(self, upload_url: str, content: bytes) -> None:
        """
        Send the contents of a file to the URL that ``files.getUploadURLExternal`` returned.

        :param upload_url: The URL.
        :param content: The contents of the file.
        :raises SlackServiceError: If the contents cannot be sent.
        """

    def _call(self, method: str, payload: SlackPayloadType, form: bool = False) -> SlackApiResponse:
        """
        Call a method of the Slack Web API, and raise an exception if it fails.

        :param method: The name of the method, e.g. ``chat.postMessage``.
        :param payload: The arguments of the method.
        :param form: True to send the arguments as a form instead of JSON.
        :returns: Slack's response, whose ``ok`` is True.
        :raises SlackServiceError: If the method fails. The message contains Slack's error, and the scope that the bot
            lacks, if that is the reason.
        """
        response = self._api(method, payload, form=form)
        if not response.ok:
            error = response.error or "unknown_error"
            if response.needed:
                error = f"{error} (the bot needs the scope {response.needed})"
            raise SlackServiceError(f"{method} failed: {error}")
        return response

    def log_not_sent(self, channel: str) -> None:
        """
        Log a warning that a message or file was not posted, because the service is not ready.

        :param channel: The channel for which it was intended.
        """
        logger.warning(
            "%s is not configured. Nothing was posted to %s.",
            self,
            channel,
        )

    def post_message(self, channel: str, text: str, thread_ts: Optional[str] = None) -> Optional[SlackMessage]:
        """
        Post a message to a channel, or as a reply in the thread of another message.

        Slack does not add previews of the links in the text. A failure is logged and not raised, so that Slack never
        breaks the work that posts to it.

        :param channel: The name of the channel, e.g. ``smarter``, or its id.
        :param text: The message, in Slack's ``mrkdwn``. Escape any text that Smarter did not write, with
            :func:`smarter.common.helpers.text_helpers.escape`, so that Slack shows it as it is, and it cannot mention
            people or channels.
        :param thread_ts: The ``ts`` of the message to reply to, or None for a new message.
        :returns: The posted message, or None if it was not posted.
        """
        if not self.ready:
            self.log_not_sent(channel)
            return None
        payload: SlackPayloadType = {
            "channel": channel,
            "text": text,
            "mrkdwn": True,
            "unfurl_links": False,
            "unfurl_media": False,
        }
        if thread_ts:
            payload["thread_ts"] = thread_ts
        try:
            response = self._call("chat.postMessage", payload)
            if not response.channel or not response.ts:
                raise SlackServiceError("chat.postMessage returned no channel or ts")
        # pylint: disable=broad-except
        except Exception as e:
            logger.error("could not post to %s: %s", channel, e)
            return None
        logger.info("posted to %s", channel)
        return SlackMessage(channel_id=response.channel, ts=response.ts)

    # pylint: disable=too-many-arguments
    def upload_file(
        self,
        channel_id: str,
        filename: str,
        content: bytes,
        thread_ts: Optional[str] = None,
        initial_comment: str = "",
        title: Optional[str] = None,
    ) -> bool:
        """
        Upload a file to a channel, or to the thread of a message.

        Slack requires three steps: ``files.getUploadURLExternal`` returns a URL, the contents are sent to that URL, and
        ``files.completeUploadExternal`` shares the file. The bot needs the scope ``files:write``. A failure is logged
        and not raised.

        :param channel_id: The id of the channel, e.g. :attr:`SlackMessage.channel_id`. A name is not accepted.
        :param filename: The name of the file, e.g. ``job.txt``.
        :param content: The contents of the file.
        :param thread_ts: The ``ts`` of the message in whose thread to share the file, or None for the channel itself.
        :param initial_comment: A message to post with the file, or empty for none.
        :param title: The title that Slack shows, or None for the name of the file.
        :returns: True if the file was uploaded and shared.
        """
        if not self.ready:
            self.log_not_sent(channel_id)
            return False
        try:
            target = self._call("files.getUploadURLExternal", {"filename": filename, "length": len(content)}, form=True)
            if not target.upload_url or not target.file_id:
                raise SlackServiceError("files.getUploadURLExternal returned no upload_url or file_id")
            self._upload(target.upload_url, content)
            payload: SlackPayloadType = {
                "files": [{"id": target.file_id, "title": title or filename}],
                "channel_id": channel_id,
            }
            if thread_ts:
                payload["thread_ts"] = thread_ts
            if initial_comment:
                payload["initial_comment"] = initial_comment
            self._call("files.completeUploadExternal", payload)
        # pylint: disable=broad-except
        except Exception as e:
            logger.error(
                "could not upload %s to %s: %s",
                filename,
                channel_id,
                e,
            )
            return False
        logger.info(
            "uploaded %s (%s bytes) to %s",
            filename,
            len(content),
            channel_id,
        )
        return True

    def find_channel_id(self, channel: str) -> str:
        """
        Return the id of a public channel.

        A name is looked up in the list of the workspace's channels, which needs the scope ``channels:read``. At most
        :data:`MAX_CHANNEL_PAGES` pages of :data:`CHANNELS_PER_PAGE` channels are read. An id is returned unchanged,
        without a request.

        :param channel: The name of the channel, e.g. ``smarter``, or its id, e.g. ``C0123456789``.
        :returns: The id of the channel.
        :raises SlackServiceError: If the service is not ready, Slack fails, or no public channel has the name. An
            archived channel is not found.
        """
        if CHANNEL_ID.match(channel):
            return channel
        if not self.ready:
            raise SlackServiceError(f"{self} is not configured")
        cursor = ""
        for _ in range(MAX_CHANNEL_PAGES):
            payload: SlackPayloadType = {
                "types": "public_channel",
                "exclude_archived": "true",
                "limit": CHANNELS_PER_PAGE,
            }
            if cursor:
                payload["cursor"] = cursor
            response = self._call("conversations.list", payload, form=True)
            for found in response.channels:
                if found.name == channel:
                    return found.id
            cursor = ""
            if response.response_metadata:
                cursor = response.response_metadata.next_cursor
            if not cursor:
                break
        raise SlackServiceError(f"no public channel is named {channel}")

    def channel_history(self, channel_id: str, limit: int) -> list[SlackHistoryMessage]:
        """
        Return the newest messages of a channel, without the replies in their threads.

        The bot needs the scope ``channels:history``, and must be a member of the channel.

        :param channel_id: The id of the channel, e.g. from :meth:`find_channel_id`. A name is not accepted.
        :param limit: The maximum number of messages.
        :returns: The messages, the newest first.
        :raises SlackServiceError: If the service is not ready, or Slack fails.
        """
        if not self.ready:
            raise SlackServiceError(f"{self} is not configured")
        response = self._call("conversations.history", {"channel": channel_id, "limit": limit}, form=True)
        return response.messages

    def permalink(self, channel_id: str, ts: str) -> str:
        """
        Return the URL that opens a message in Slack.

        The bot needs no scope for it.

        :param channel_id: The id of the channel.
        :param ts: The timestamp of the message.
        :returns: The URL, e.g. ``https://example.slack.com/archives/C0123456789/p1700000000000100``.
        :raises SlackServiceError: If the service is not ready, or Slack fails.
        """
        if not self.ready:
            raise SlackServiceError(f"{self} is not configured")
        response = self._call("chat.getPermalink", {"channel": channel_id, "message_ts": ts}, form=True)
        if not response.permalink:
            raise SlackServiceError("chat.getPermalink returned no permalink")
        return response.permalink


class SlackWebApiService(SlackService):
    """
    The connection to the real Slack, as the bot whose token is in ``smarter_settings.subsystem_slack_bot_token``.

    :func:`get_slack` creates one instance for each Python process. The service is ready when the token is set. Whether
    Slack accepts the token is known only when a message is posted.

    The token permits anyone who has it to act as the bot, so the class protects it. It is sent only to
    :data:`SLACK_API_URL`, redirects are not followed, and a file is sent only to an ``https`` address of Slack, without
    the token. The token is never logged.

    In the unit tests the service is never ready, so that a test cannot post to a real workspace, unless
    ``allow_in_tests`` is True.

    :param allow_in_tests: True to permit requests in the unit tests, normally with ``requests`` mocked.
    """

    def __init__(self, allow_in_tests: bool = False, **kwargs):
        super().__init__(provider_name="slack", **kwargs)
        self.allow_in_tests = allow_in_tests

    @property
    def ready(self) -> bool:
        """
        Whether a bot token is configured.

        Slack itself is not contacted.

        The value is always False in the unit tests, unless ``allow_in_tests`` is True.
        """
        if running_unit_tests() and not self.allow_in_tests:
            return False
        return smarter_settings.subsystem_slack_bot_token is not None

    def _api(self, method: str, payload: SlackPayloadType, form: bool = False) -> SlackApiResponse:
        """
        Call a method of the Slack Web API with an HTTP POST request, authenticated with the bot's token.

        :param method: The name of the method, e.g. ``chat.postMessage``.
        :param payload: The arguments of the method.
        :param form: True to send the arguments as a form instead of JSON.
        :returns: Slack's response, whether or not the method succeeded.
        :raises SlackServiceError: If no token is configured, Slack cannot be reached, or the response is not one of the
            Web API. The message never contains the token.
        """
        token = smarter_settings.subsystem_slack_bot_token
        if token is None:
            raise SlackServiceError("smarter_settings.subsystem_slack_bot_token is not configured")
        headers = {"Authorization": f"Bearer {token.get_secret_value()}"}
        if form:
            body: Union[SlackPayloadType, bytes] = payload
        else:
            headers["Content-Type"] = "application/json; charset=utf-8"
            body = json.dumps(payload).encode("utf-8")
        try:
            response = requests.post(
                f"{SLACK_API_URL}{method}", data=body, headers=headers, timeout=REQUEST_TIMEOUT, allow_redirects=False
            )
        except requests.exceptions.RequestException as e:
            raise SlackServiceError(f"{method}: Slack could not be reached: {type(e).__name__}") from e
        if response.status_code != 200:
            raise SlackServiceError(f"{method}: Slack responded with HTTP {response.status_code}")
        try:
            return SlackApiResponse.model_validate(response.json())
        except ValueError as e:
            raise SlackServiceError(f"{method}: Slack's response is not a Web API response") from e

    def _upload(self, upload_url: str, content: bytes) -> None:
        """
        Send the contents of a file to a URL of Slack, without the bot's token.

        :param upload_url: The URL that Slack returned. It must be an ``https`` URL of :data:`SLACK_UPLOAD_DOMAIN`.
        :param content: The contents of the file.
        :raises SlackServiceError: If the URL is not one of Slack, Slack cannot be reached, or it refuses the file.
        """
        url = urlparse(upload_url)
        host = (url.hostname or "").lower()
        if url.scheme != "https" or not (host == SLACK_UPLOAD_DOMAIN or host.endswith(f".{SLACK_UPLOAD_DOMAIN}")):
            raise SlackServiceError(f"the upload url is not a {SLACK_UPLOAD_DOMAIN} https url: {url.scheme}://{host}")
        try:
            response = requests.post(
                upload_url,
                data=content,
                headers={"Content-Type": "application/octet-stream"},
                timeout=UPLOAD_TIMEOUT,
                allow_redirects=False,
            )
        except requests.exceptions.RequestException as e:
            raise SlackServiceError(f"the upload could not reach Slack: {type(e).__name__}") from e
        if response.status_code != 200:
            raise SlackServiceError(f"the upload failed with HTTP {response.status_code}")


@dataclass
class PostedSlackMessage:
    """
    A message that :class:`InMemorySlackService` accepted, kept so that a test can verify what was posted.

    Unlike :class:`SlackMessage`, which only identifies a message, it contains the text. Nothing was really posted.

    **Fields**

    - ``channel`` and ``channel_id``: the channel as the caller named it, and the id that the service made from it.
    - ``text``: the message, in ``mrkdwn``.
    - ``ts``: the timestamp that the service assigned. The first message has ``1700000000.000001``.
    - ``thread_ts``: the ``ts`` of the message to which this one replies, or None.
    """

    channel: str
    """The channel, as the caller named it."""

    channel_id: str
    text: str
    ts: str
    thread_ts: Optional[str] = None


@dataclass
class UploadedSlackFile:
    """
    A file that :class:`InMemorySlackService` accepted, kept so that a test can verify what was uploaded.

    An instance is created only when the upload is completed, so a failure in any of its three steps leaves none.

    **Fields**

    - ``channel_id``: the channel in which the file was shared.
    - ``filename``, ``title`` and ``content``: the file. The title is the name of the file if the caller gave none.
    - ``thread_ts``: the ``ts`` of the message in whose thread the file was shared, or None.
    - ``initial_comment``: the message that was posted with the file, or empty.
    """

    channel_id: str
    filename: str
    title: str
    content: bytes
    thread_ts: Optional[str] = None
    initial_comment: str = ""


class InMemorySlackService(SlackService):
    """
    A substitute for Slack that keeps the messages and files in memory, for tests and local development.

    A test installs it with :func:`configure_slack`, runs the code that posts, and inspects the result:

    .. code-block:: python

        slack = InMemorySlackService()
        configure_slack(lambda: slack)
        infrastructure.slack.post_message("smarter", "*Deployed*")
        slack.messages[0].text  # "*Deployed*"
        configure_slack(None)

    The messages are in ``messages``, and the files in ``files``. The id of a channel is the letter C and the channel's
    name in upper case, e.g. ``CSMARTER``. The channels that can be found are those to which something was posted.

    To test a failure, assign an error to the name of a Web API method in :attr:`errors`.

    :param ready: Whether the service is ready. Pass False to test a platform without Slack.
    """

    def __init__(self, ready: bool = True, **kwargs):
        super().__init__(provider_name="memory", **kwargs)
        self._ready = ready
        self.messages: list[PostedSlackMessage] = []
        self.files: list[UploadedSlackFile] = []
        self.errors: dict[str, str] = {}
        """Set a Web API method's error, e.g. ``{"files.getUploadURLExternal": "missing_scope"}``, to make it fail."""
        self._uploads: dict[str, tuple[str, Optional[bytes]]] = {}

    @property
    def ready(self) -> bool:
        """Whether the service is ready, as the constructor set it."""
        return self._ready

    @staticmethod
    def channel_id(channel: str) -> str:
        """
        Return the id that this service gives to a channel.

        :param channel: The name of the channel, e.g. ``smarter``, or its id.
        :returns: The id, e.g. ``CSMARTER``. Text in upper case that begins with C is taken to be an id, and returned
            unchanged.
        """
        return channel if channel.startswith("C") and channel.isupper() else f"C{channel.upper()}"

    def _api(self, method: str, payload: SlackPayloadType, form: bool = False) -> SlackApiResponse:
        """
        Simulate a method of the Slack Web API.

        :param method: The name of the method, e.g. ``chat.postMessage``.
        :param payload: The arguments of the method.
        :param form: Ignored.
        :returns: The response. It is a failure if :attr:`errors` contains the method, or the service does not simulate
            it.
        """
        if method in self.errors:
            return SlackApiResponse(ok=False, error=self.errors[method])
        if method == "chat.postMessage":
            channel = str(payload["channel"])
            ts = f"1700000000.{len(self.messages) + 1:06d}"
            thread_ts = payload.get("thread_ts")
            self.messages.append(
                PostedSlackMessage(
                    channel=channel,
                    channel_id=self.channel_id(channel),
                    text=str(payload["text"]),
                    ts=ts,
                    thread_ts=str(thread_ts) if thread_ts else None,
                )
            )
            return SlackApiResponse(ok=True, channel=self.channel_id(channel), ts=ts)
        if method == "files.getUploadURLExternal":
            file_id = f"F{len(self._uploads) + 1:08d}"
            self._uploads[file_id] = (str(payload["filename"]), None)
            return SlackApiResponse(ok=True, file_id=file_id, upload_url=f"https://files.slack.com/upload/v1/{file_id}")
        if method == "files.completeUploadExternal":
            files = payload.get("files")
            if not isinstance(files, list) or not files:
                return SlackApiResponse(ok=False, error="invalid_arguments")
            file_id = files[0]["id"]
            filename, content = self._uploads.get(file_id, ("", None))
            if content is None:
                return SlackApiResponse(ok=False, error="file_not_found")
            thread_ts = payload.get("thread_ts")
            self.files.append(
                UploadedSlackFile(
                    channel_id=str(payload["channel_id"]),
                    filename=filename,
                    title=files[0]["title"],
                    content=content,
                    thread_ts=str(thread_ts) if thread_ts else None,
                    initial_comment=str(payload.get("initial_comment", "")),
                )
            )
            return SlackApiResponse(ok=True)
        if method == "conversations.list":
            return self._list_channels()
        if method == "conversations.history":
            return self._history(str(payload["channel"]), int(str(payload["limit"])))
        if method == "chat.getPermalink":
            channel_id = str(payload["channel"])
            ts = str(payload["message_ts"]).replace(".", "")
            return SlackApiResponse(ok=True, permalink=f"https://example.slack.com/archives/{channel_id}/p{ts}")
        return SlackApiResponse(ok=False, error="unknown_method")

    def _list_channels(self) -> SlackApiResponse:
        """
        Simulate ``conversations.list``: return every channel to which a message was posted, on one page.

        :returns: The response, without a cursor.
        """
        channels = []
        seen = set()
        for message in self.messages:
            if message.channel_id in seen:
                continue
            seen.add(message.channel_id)
            name = message.channel.lstrip("#").lower()
            channels.append(SlackChannel(id=message.channel_id, name=name))
        return SlackApiResponse(ok=True, channels=channels, response_metadata=SlackResponseMetadata())

    def _history(self, channel_id: str, limit: int) -> SlackApiResponse:
        """
        Simulate ``conversations.history``: return the messages of a channel, without replies, the newest first.

        :param channel_id: The id of the channel.
        :param limit: The maximum number of messages.
        :returns: The response. It has no messages if the channel is unknown.
        """
        found = []
        for message in reversed(self.messages):
            if message.channel_id != channel_id:
                continue
            if message.thread_ts:
                continue
            found.append(SlackHistoryMessage(ts=message.ts, text=message.text))
        return SlackApiResponse(ok=True, messages=found[:limit])

    def _upload(self, upload_url: str, content: bytes) -> None:
        """
        Keep the contents of a file until ``files.completeUploadExternal`` shares it.

        :param upload_url: The URL that the simulated ``files.getUploadURLExternal`` returned.
        :param content: The contents of the file.
        :raises SlackServiceError: If the URL was not returned by this service.
        """
        file_id = upload_url.rsplit("/", 1)[-1]
        if file_id not in self._uploads:
            raise SlackServiceError(f"unknown upload url: {upload_url}")
        self._uploads[file_id] = (self._uploads[file_id][0], content)


_slack_factory: Optional[Callable[[], SlackService]] = None
_slack: Optional[SlackService] = None


def configure_slack(factory: Optional[Callable[[], SlackService]]) -> None:
    """
    Set the function that creates the Slack service, normally so that a test can replace Slack.

    The current service is discarded, and the next call of :func:`get_slack` creates another.

    :param factory: A function that returns the service, or None to restore the default, :class:`SlackWebApiService`.
    """
    global _slack_factory, _slack  # pylint: disable=global-statement
    _slack_factory = factory
    _slack = None


def get_slack() -> SlackService:
    """
    Return the Slack service of this process, and create it if necessary.

    :returns: The service that the function given to :func:`configure_slack` created, or a :class:`SlackWebApiService`
        by default.
    """
    global _slack  # pylint: disable=global-statement
    if _slack is None:
        _slack = _slack_factory() if _slack_factory is not None else SlackWebApiService()
    return _slack


__all__ = [
    "InMemorySlackService",
    "PostedSlackMessage",
    "SlackApiResponse",
    "SlackChannel",
    "SlackHistoryMessage",
    "SlackMessage",
    "SlackService",
    "SlackWebApiService",
    "UploadedSlackFile",
    "configure_slack",
    "get_slack",
]
