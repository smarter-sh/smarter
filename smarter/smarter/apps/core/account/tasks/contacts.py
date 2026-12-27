"""
The Celery task that invites new users to Smarter's Slack community, a few days after they join.

Someone who joins an account receives a welcome email immediately, with what they need to start. The invitation to the
Slack community, where users help each other, is more useful once they have tried the platform, so it follows as a
separate email. Nothing happens on the platform at that moment that could send it, so a scheduled task looks for the
people whose invitation is due.

**How it works**

1. On Monday, Jane joins an account, and :meth:`~smarter.apps.core.account.models.AccountContact.save` sends her the
   welcome email, and records when.
2. Celery Beat sends :func:`send_slack_invitation_emails` every hour. Jane isn't due until two days have passed
   (:data:`~smarter.apps.core.account.const.SLACK_INVITATION_EMAIL_DELAY`).
3. On Wednesday, the next run finds her, sends the invitation, and records that too, so that she never receives a second
   one.

**Rules**

- The task does nothing unless the ``ENABLE_SLACK_INVITATION_EMAIL`` waffle switch is on and the platform's email
  service is configured.
- A person who has unsubscribed isn't invited.
- An invitation that couldn't be sent is tried again an hour later.
- Only Celery Beat sends the task. No other code queues it (ADR-030, rule 10).
"""

from smarter.apps.core.account.const import TASK_NAME_PREFIX
from smarter.apps.core.account.models.account_contact import AccountContact
from smarter.apps.core.infrastructure.services import infrastructure
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[waffle.SmarterWaffleSwitches.TASK_LOGGING, waffle.SmarterWaffleSwitches.ACCOUNT_LOGGING]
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
    Send the Slack invitation email to every account contact who is due to receive it.

    A contact is due if they were sent the welcome email at least two days ago, and were neither invited nor
    unsubscribed. See :meth:`AccountContact.send_slack_invitation_emails()
    <smarter.apps.core.account.models.AccountContact.send_slack_invitation_emails>`. Celery Beat sends the task every
    hour.

    The task does nothing unless the ``ENABLE_SLACK_INVITATION_EMAIL`` waffle switch is active, which it isn't by
    default. It also does nothing while the platform's email service isn't configured, because otherwise the contacts
    would be claimed and released every hour without receiving anything.

    :returns: The number of emails sent.
    """
    if not waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_SLACK_INVITATION_EMAIL):
        logger.debug(
            "the %s waffle switch is not active. Sending no Slack invitation emails.",
            waffle.SmarterWaffleSwitches.ENABLE_SLACK_INVITATION_EMAIL,
        )
        return 0
    if not infrastructure.email.ready:
        logger.warning("the email service is not configured. Sending no Slack invitation emails.")
        return 0
    return AccountContact.send_slack_invitation_emails()


__all__ = ["send_slack_invitation_emails"]
