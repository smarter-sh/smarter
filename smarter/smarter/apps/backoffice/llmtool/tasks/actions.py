"""
Celery tasks for the LLM's actions: send what an action tool queued.

An action tool's call (:mod:`smarter.apps.backoffice.llmtool.actions.toolkit`) queues :func:`send_action_email` or
:func:`post_action_slack_message` once its text has passed the LLMClient's Guardrails, so that the prompt never waits
for the email service or Slack. Each task is queued by a function of :mod:`smarter.apps.backoffice.llmtool.tasks.queue`,
never with ``.delay()`` or ``.apply_async()`` (ADR-030, rule 10).

An action's text was written for someone, so nothing here logs it.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.actions.email import (
    send_action_email as send_email,
)
from smarter.apps.backoffice.llmtool.actions.slack import (
    post_action_slack_message as post_slack_message,
)
from smarter.apps.backoffice.llmtool.const import TASK_NAME_PREFIX
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])


@app.task(name=f"{TASK_NAME_PREFIX}.send_action_email", queue=smarter_settings.app_llmclient_tasks_celery_task_queue)
def send_action_email(llmclient_id: int, prompt_id: Optional[int], subject: str, body: str) -> Optional[bool]:
    """
    Send the email that an LLM's action queued, to the addresses of its LLMClient's manifest.

    :param llmclient_id: The LLMClient's id.
    :param prompt_id: The id of the prompt that took the action, or None.
    :param subject: The subject that the LLM wrote, screened by the LLMClient's Guardrails.
    :param body: The text that the LLM wrote, screened by the LLMClient's Guardrails.
    :returns: Whether the email service sent it, or None if the LLMClient no longer sends email.
    """
    logger.debug("prompt %s: sending the email of llmclient %s", prompt_id, llmclient_id)
    sent = send_email(llmclient_id, subject, body)
    return sent


@app.task(
    name=f"{TASK_NAME_PREFIX}.post_action_slack_message", queue=smarter_settings.app_llmclient_tasks_celery_task_queue
)
def post_action_slack_message(llmclient_id: int, prompt_id: Optional[int], text: str) -> Optional[bool]:
    """
    Post the Slack message that an LLM's action queued, to the channel of its LLMClient's manifest.

    :param llmclient_id: The LLMClient's id.
    :param prompt_id: The id of the prompt that took the action, or None.
    :param text: The text that the LLM wrote, screened by the LLMClient's Guardrails.
    :returns: Whether Slack took it, or None if the LLMClient no longer posts to an allowed channel.
    """
    logger.debug("prompt %s: posting the Slack message of llmclient %s", prompt_id, llmclient_id)
    posted = post_slack_message(llmclient_id, text)
    return posted
