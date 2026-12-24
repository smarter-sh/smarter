"""
Post the Slack message that an LLM's action queued, through the platform's Slack service.

The worker runs it (:func:`smarter.apps.backoffice.llmtool.tasks.actions.post_action_slack_message`). The channel comes
from the LLMClient's manifest as it is when the message is posted, never from the prompt, and must still be one of the
platform's ``SMARTER_SUBSYSTEM_SLACK_ACTION_CHANNELS``, so a message always goes where the manifest and the operator say.

The text is escaped, so that it is shown as it was written, and can't mention people or channels, e.g. ``<!channel>``.
Its text was written for someone, so nothing here logs it.
"""

from typing import Optional

from smarter.apps.core.infrastructure.services import infrastructure
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings
from smarter.common.helpers.text_helpers import escape
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])


def post_action_slack_message(llmclient_id: int, text: str) -> Optional[bool]:
    """
    Post an action's message to the channel of the LLMClient's ``spec.config.actions.slack``.

    :param llmclient_id: The LLMClient's id.
    :param text: The text that the LLM wrote, screened.
    :returns: Whether Slack took the message, or None if the LLMClient no longer exists, no longer posts to Slack, or
        names a channel that the platform no longer allows.
    """
    llmclient = LLMClient.objects.filter(pk=llmclient_id).first()
    if llmclient is None:
        logger.warning("llmclient %s no longer exists: its Slack message was not posted", llmclient_id)
        return None
    settings = llmclient.actions_settings()
    if settings is None or settings.slack is None:
        logger.warning("llmclient %s no longer posts to Slack: its message was not posted", llmclient_id)
        return None
    channel = settings.slack.channel
    if channel not in smarter_settings.subsystem_slack_action_channels:
        logger.warning("llmclient %s: the platform no longer allows its Slack channel: not posted", llmclient_id)
        return None
    escaped = escape(text)
    message = infrastructure.slack.post_message(channel, escaped)
    posted = message is not None
    logger.info("llmclient %s: a Slack message was posted: %s", llmclient_id, posted)
    return posted


__all__ = ["post_action_slack_message"]
