"""
The newest messages of the platform's Slack channel, for the dashboard's Latest Runtime Activity widget.

The channel is ``smarter_settings.subsystem_slack_activity_channel``, e.g. ``smarter``, where The
Smarter Project's workflows post their results. Reading it needs the Slack bot token, which only
the worker holds of the pods that run all day (ADR-038), so the reading is split in two:

1. Every five minutes, Celery Beat sends
   :func:`smarter.apps.backoffice.dashboard.tasks.community.refresh_slack_activity` to the worker, which calls
   :func:`refresh_slack_activity`: it reads the channel's newest messages with
   :func:`slack_activity`, and so replaces their cached copy.
2. The app's dashboard api calls :func:`latest_slack_activity`, which reads that cached copy. The
   app holds no token, so on a miss :func:`slack_activity` fails at once, without a request to
   Slack, and the widget gets an empty list, and hides itself.

Each message is shown as its first line, as plain text: Slack's markup (``*bold*``, links,
mentions, emoji codes) is removed by :func:`plain_text`. A message's author is never read, and
nothing of a message is logged. Messages that announce a change to the channel, e.g. that someone
joined it, are left out.
"""

import html
import re
from datetime import datetime, timezone

from cache_results import cache_results

from smarter.apps.backoffice.dashboard.community.blog import shortened
from smarter.apps.backoffice.dashboard.community.models import SlackActivityMessage
from smarter.apps.backoffice.dashboard.const import (
    SLACK_ACTIVITY_CACHE_TIMEOUT,
    SLACK_ACTIVITY_TEXT_LENGTH,
    SLACK_CHANNEL_ID_CACHE_TIMEOUT,
)
from smarter.apps.core.infrastructure.exceptions import SlackServiceError
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.apps.core.infrastructure.services.slack import (
    CHANNEL_ID,
    SlackHistoryMessage,
)
from smarter.common.conf import smarter_settings
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)

SKIPPED_SUBTYPES = frozenset(
    {
        "channel_join",
        "channel_leave",
        "channel_topic",
        "channel_purpose",
        "channel_name",
        "channel_archive",
        "channel_unarchive",
        "channel_convert_to_private",
        "channel_convert_to_public",
        "pinned_item",
        "unpinned_item",
        "bot_add",
        "bot_remove",
        "message_deleted",
        "tombstone",
    }
)
"""The subtypes of the messages that announce a change to the channel, rather than say something, which are left out."""

HISTORY_PER_MESSAGE = 3
"""How many of the channel's newest messages to read for each one shown, since some are left out."""

EMOJI = {
    "white_check_mark": "✅",
    "heavy_check_mark": "✔️",
    "x": "❌",
    "warning": "⚠️",
    "rotating_light": "🚨",
    "rocket": "🚀",
    "tada": "🎉",
    "red_circle": "🔴",
    "large_green_circle": "🟢",
    "large_yellow_circle": "🟡",
    "hourglass": "⌛",
    "package": "📦",
    "bug": "🐛",
    "fire": "🔥",
}
"""The emoji codes of the channel's workflow results, e.g. ``:white_check_mark:``, as emoji.

Other codes are removed.
"""

LINK_WITH_LABEL = re.compile(r"<(?:https?|mailto):[^|>]*\|([^>]*)>")
"""A link with a label, ``<https://example.com|label>``: its label is kept."""

LINK = re.compile(r"<((?:https?|mailto):[^>]*)>")
"""A bare link, ``<https://example.com>``: its url is kept."""

CHANNEL_MENTION = re.compile(r"<#[A-Z0-9]+\|([^>]*)>")
"""A mention of a channel, ``<#C0123456789|general>``: ``#general`` is kept."""

SPECIAL_MENTION = re.compile(r"<!(here|channel|everyone)(?:\|[^>]*)?>")
"""``<!here>``, ``<!channel>`` and ``<!everyone>``: ``@here`` and so on are kept."""

OTHER_MARKUP = re.compile(r"<[^>]*>")
"""Any other ``<...>``, e.g. a mention of a person, ``<@U0123456789>``, which is removed, so that no name is shown."""

EMOJI_CODE = re.compile(r":([a-z0-9_+\-]+):")
"""An emoji code, e.g. ``:rocket:``."""

FORMATTING = re.compile(r"[*~`]")
"""Slack's bold, strike-through and code marks.

Underscores are kept, since names such as ``email_job_log`` have them.
"""


def emoji(match: re.Match) -> str:
    """Return the emoji of an emoji code, or nothing for one that :data:`EMOJI` doesn't know."""
    code = match.group(1)
    return EMOJI.get(code, "")


def plain_text(mrkdwn: str) -> str:
    """
    Return the first line of a Slack message as plain text, without Slack's markup.

    The first line of a workflow's result is its title, and the rest, often a code block, its
    details. Links keep their labels, channel mentions their names, and mentions of people are
    removed.

    :param mrkdwn: The message, in Slack's ``mrkdwn``, e.g.
        ``:white_check_mark: *Deployed* <https://github.com/...|v0.50.0>\\n```...````.
    :returns: e.g. ``✅ Deployed v0.50.0``, or an empty string.
    """
    before_code = mrkdwn.split("```", 1)[0]
    lines = before_code.splitlines()
    first_line = ""
    for line in lines:
        if line.strip():
            first_line = line
            break
    text = LINK_WITH_LABEL.sub(r"\1", first_line)
    text = LINK.sub(r"\1", text)
    text = CHANNEL_MENTION.sub(r"#\1", text)
    text = SPECIAL_MENTION.sub(r"@\1", text)
    text = OTHER_MARKUP.sub("", text)
    text = EMOJI_CODE.sub(emoji, text)
    text = FORMATTING.sub("", text)
    text = html.unescape(text)
    words = text.split()
    one_line = " ".join(words)
    retval = shortened(one_line, SLACK_ACTIVITY_TEXT_LENGTH)
    return retval


def posted_at(ts: str) -> str:
    """
    Return when a Slack message was posted, from its timestamp.

    :param ts: The message's timestamp, e.g. ``1700000000.000100``, seconds since the epoch.
    :returns: e.g. ``2023-11-14T22:13:20Z``.
    """
    seconds = float(ts)
    when = datetime.fromtimestamp(int(seconds), tz=timezone.utc)
    retval = when.isoformat().replace("+00:00", "Z")
    return retval


def is_shown(message: SlackHistoryMessage) -> bool:
    """
    Return whether a message is one that Latest Runtime Activity shows: not a change to the channel, and not empty.

    :param message: The message.
    :returns: True if it is shown.
    """
    if message.subtype in SKIPPED_SUBTYPES:
        return False
    text = plain_text(message.text)
    return bool(text)


@cache_results(timeout=SLACK_CHANNEL_ID_CACHE_TIMEOUT)
def slack_channel_id(channel: str) -> str:
    """
    Return the id of the Slack channel, by its name or id.

    Cached for a day.

    :param channel: The channel's name, e.g. ``smarter``, or its id.
    :returns: Its id.
    :raises SlackServiceError: If Slack is not configured, failed, or has no such channel, which is not cached.
    """
    return infrastructure.slack.find_channel_id(channel)


@cache_results(timeout=SLACK_ACTIVITY_CACHE_TIMEOUT)
def slack_activity(channel: str, count: int) -> list[SlackActivityMessage]:
    """
    Return the newest messages of a Slack channel, as Latest Runtime Activity shows them.

    The worker calls it from :func:`refresh_slack_activity`, and the app reads what it cached.

    :param channel: The channel's name, e.g. ``smarter``, or its id.
    :param count: The most messages to return.
    :returns: The messages, the newest first.
    :raises SlackServiceError: If Slack is not configured, as in the app, or failed, which is not cached.
    """
    channel_id = slack_channel_id(channel)
    history = infrastructure.slack.channel_history(channel_id, count * HISTORY_PER_MESSAGE)
    messages: list[SlackActivityMessage] = []
    for message in history:
        if len(messages) >= count:
            break
        if not is_shown(message):
            continue
        url = infrastructure.slack.permalink(channel_id, message.ts)
        shown = SlackActivityMessage(
            text=plain_text(message.text),
            posted_at=posted_at(message.ts),
            url=url,
        )
        messages.append(shown)
    return messages


def activity_channel_name() -> str:
    """
    Return the name of the configured Slack channel, to show, or an empty string.

    :returns: The channel's name, e.g. ``smarter``, or empty if none is configured, or it is configured by its id.
    """
    channel = smarter_settings.subsystem_slack_activity_channel
    if not channel:
        return ""
    if CHANNEL_ID.match(channel):
        return ""
    return channel


def latest_slack_activity(count: int) -> list[SlackActivityMessage]:
    """
    Return the cached newest messages of the configured Slack channel, for the dashboard's Latest Runtime Activity widget.

    :param count: The most messages to return.
    :returns: The messages, the newest first, or an empty list if no channel is configured, or the worker hasn't
        cached them.
    """
    channel = smarter_settings.subsystem_slack_activity_channel
    if not channel:
        return []
    try:
        messages = slack_activity(channel, count)
    except SlackServiceError as e:
        # the app holds no token: a miss means that the worker hasn't read the channel yet, or couldn't.
        logger.debug("the Slack channel's newest messages are not cached: %s", e)
        return []
    return messages


def refresh_slack_activity(count: int) -> int:
    """
    Read the newest messages of the configured Slack channel again, and cache them, in the worker.

    :param count: The most messages to cache.
    :returns: The number of messages cached.
    :raises SlackServiceError: If Slack is not configured, or failed. The cached messages are dropped.
    """
    channel = smarter_settings.subsystem_slack_activity_channel
    if not channel:
        logger.debug("no Slack channel is configured: nothing to refresh.")
        return 0
    slack_activity.invalidate(channel, count)
    messages = slack_activity(channel, count)
    logger.debug("cached %s messages of Slack #%s.", len(messages), channel)
    return len(messages)
