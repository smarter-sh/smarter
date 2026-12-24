"""
Send the email that an LLM's action queued, through the platform's email service.

The worker runs it (:func:`smarter.apps.backoffice.llmtool.tasks.actions.send_action_email`). The addresses come from the
LLMClient's manifest as it is when the email is sent, never from the prompt, so an email always goes where the manifest
says.

Its text was written for someone, and its addresses are people's, so nothing here logs either.
"""

from typing import Optional

from smarter.apps.core.infrastructure.services import infrastructure
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING])


def action_subject(prefix: str, subject: str) -> str:
    """
    Return an email's subject, with the manifest's prefix before the LLM's subject.

    :param prefix: ``spec.config.actions.email.subjectPrefix``, which may be empty.
    :param subject: The subject that the LLM wrote.
    :returns: For example ``[Stackademy] A seat in Python 101``.
    """
    if not prefix:
        return subject
    full_subject = f"{prefix} {subject}"
    return full_subject


def send_action_email(llmclient_id: int, subject: str, body: str) -> Optional[bool]:
    """
    Send an action's email to the addresses of the LLMClient's ``spec.config.actions.email``.

    No copy goes to the platform's admin: the email belongs to the LLMClient's account.

    :param llmclient_id: The LLMClient's id.
    :param subject: The subject that the LLM wrote, screened.
    :param body: The text that the LLM wrote, screened.
    :returns: Whether the email service sent it, or None if the LLMClient no longer exists, or no longer sends email.
    """
    llmclient = LLMClient.objects.filter(pk=llmclient_id).first()
    if llmclient is None:
        logger.warning("llmclient %s no longer exists: its email was not sent", llmclient_id)
        return None
    settings = llmclient.actions_settings()
    if settings is None or settings.email is None:
        logger.warning("llmclient %s no longer sends email: its email was not sent", llmclient_id)
        return None
    email = settings.email
    full_subject = action_subject(email.subjectPrefix, subject)
    recipients = [str(address) for address in email.to]
    sent = infrastructure.email.send_email(subject=full_subject, body=body, to=recipients, bcc_admin=False)
    logger.info("llmclient %s: an email to %s addresses was sent: %s", llmclient_id, len(recipients), sent)
    return sent


__all__ = ["action_subject", "send_action_email"]
