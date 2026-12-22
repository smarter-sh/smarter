"""
Celery tasks for account contacts.

Each is queued by a function of :mod:`smarter.apps.core.account.tasks.queue`, never with ``.delay()`` (ADR-030, rule 10),
or sent by Celery Beat.
"""

from smarter.apps.core.account.const import TASK_NAME_PREFIX
from smarter.apps.core.account.models.account_contact import AccountContact
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.ACCOUNT_LOGGING]
)


@app.task(
    name=f"{TASK_NAME_PREFIX}.send_slack_invitation_emails",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def send_slack_invitation_emails() -> int:
    """
    Top-level Celery task for inviting account contacts to the Slack workspace.

    Sends the Slack invitation email to every account contact who was sent the welcome email at
    least two days ago, and was neither invited nor unsubscribed, with
    :meth:`AccountContact.send_slack_invitation_emails()
    <smarter.apps.core.account.models.AccountContact.send_slack_invitation_emails>`. Scheduled hourly
    via Celery Beat.

    It does nothing unless the ``ENABLE_SLACK_INVITATION_EMAIL`` waffle switch is active, which it
    isn't by default, or while the platform's email service isn't configured, so that the contacts
    aren't claimed and released every hour for nothing.

    :returns: The number of emails sent.
    """
    if not waffle.switch_is_active(SmarterWaffleSwitches.ENABLE_SLACK_INVITATION_EMAIL):
        logger.debug(
            "the %s waffle switch is not active. Sending no Slack invitation emails.",
            SmarterWaffleSwitches.ENABLE_SLACK_INVITATION_EMAIL,
        )
        return 0
    if not infrastructure.email.ready:
        logger.warning("the email service is not configured. Sending no Slack invitation emails.")
        return 0
    return AccountContact.send_slack_invitation_emails()


__all__ = ["send_slack_invitation_emails"]
