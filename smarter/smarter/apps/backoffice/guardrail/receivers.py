"""
Logs what guardrails do, and clears the web console's cached list when a Guardrail changes.

Each signal of :mod:`smarter.apps.backoffice.guardrail.signals` has a receiver here that logs it. The log entries name
the guardrail, the stage and the outcome, but not what the guardrail matched, because it may be personal data.

.. note::

    **Experimental.** The Guardrail was designed and coded by Claude Code (Anthropic's Claude Opus 5.5), with Lawrence
    McDaniel as co-author. It is experimental, and will be documented.
"""

# pylint: disable=W0613,C0115

from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver

from smarter.lib import logging
from smarter.lib.django.listview_cache import connect_listview_cache
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .models import Guardrail
from .signals import (
    guardrail_blocked,
    guardrail_called,
    guardrail_escalated,
    guardrail_failed,
    guardrail_triggered,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.GUARDRAIL_LOGGING])


@receiver(guardrail_called, dispatch_uid="guardrail_called")
def handle_guardrail_called(sender, guardrail: Guardrail, **kwargs):
    """
    Log a request to a Guardrail's api, at DEBUG.

    :param sender: The class that sent the signal, a Guardrail api view.
    :param guardrail: The Guardrail that the request reads or changes.
    :param kwargs: The other signal arguments: ``request`` (unused).
    """
    logger.debug("called %s (id %s)", guardrail, guardrail.pk)


@receiver(post_save, sender=Guardrail)
def guardrail_saved(sender, instance: Guardrail, created: bool, **kwargs):
    """
    Log a created or updated Guardrail, with its name and id.

    Its serialized fields are not logged: they include the owner's user profile, whose
    email address is personal data.

    :param sender: The model class, :class:`~smarter.apps.backoffice.guardrail.models.Guardrail`.
    :param instance: The saved Guardrail.
    :param created: True if the Guardrail was created, False if it was updated.
    :param kwargs: The other ``post_save`` arguments.
    """
    action = "created" if created else "updated"
    logger.info("%s %s (id %s)", action, instance, instance.pk)


@receiver(pre_delete, sender=Guardrail)
def guardrail_deleted(sender, instance: Guardrail, **kwargs):
    """
    Log a Guardrail that is about to be deleted.

    :param sender: The model class, :class:`~smarter.apps.backoffice.guardrail.models.Guardrail`.
    :param instance: The Guardrail being deleted.
    :param kwargs: The other ``pre_delete`` arguments.
    """
    logger.info("%s", instance)


@receiver(guardrail_triggered, dispatch_uid="guardrail_triggered")
def handle_guardrail_triggered(sender, guardrail: Guardrail, stage: str, disposition: str, **kwargs):
    """
    Log a triggered guardrail.

    What it matched is not logged, because it may be personal data.

    :param sender: The class that sent the signal.
    :param guardrail: The Guardrail.
    :param stage: The stage it ran on, e.g. ``input``.
    :param disposition: What it did.
    :param kwargs: The other signal arguments.
    """
    logger.info(
        "%s %s: %s",
        guardrail.name,
        stage,
        disposition,
    )


@receiver(guardrail_blocked, dispatch_uid="guardrail_blocked")
def handle_guardrail_blocked(sender, guardrail: Guardrail, stage: str, message: str, **kwargs):
    """
    Log a blocked message or reply.

    :param sender: The object that sent the signal.
    :param guardrail: The Guardrail that blocked it.
    :param stage: The stage it ran at, e.g. ``input`` or ``output``.
    :param message: The message shown to the user in place of the blocked content.
    :param kwargs: The other signal arguments.
    """
    logger.warning(
        "%s blocked the %s: %s",
        guardrail.name,
        stage,
        message,
    )


@receiver(guardrail_escalated, dispatch_uid="guardrail_escalated")
def handle_guardrail_escalated(sender, guardrail: Guardrail, stage: str, event=None, **kwargs):
    """
    Log an escalation to human review, as a warning.

    The event awaits review in the Smarter admin.

    :param sender: The class that sent the signal.
    :param guardrail: The Guardrail.
    :param stage: The stage it ran on, e.g. ``input``.
    :param event: The recorded event, or None.
    :param kwargs: The other signal arguments.
    """
    logger.warning(
        "%s escalated the %s to human review, severity %s, event %s",
        guardrail.name,
        stage,
        guardrail.severity,
        event.pk if event else None,
    )


@receiver(guardrail_failed, dispatch_uid="guardrail_failed")
def handle_guardrail_failed(sender, guardrail: Guardrail, stage: str, error: str, fail_closed: bool, **kwargs):
    """
    Log a guardrail that failed to run.

    :param sender: The object that sent the signal.
    :param guardrail: The Guardrail that failed.
    :param stage: The stage it ran at.
    :param error: The error message.
    :param fail_closed: True if the failure blocked the content, False if it was let through.
    :param kwargs: The other signal arguments.
    """
    logger.error(
        "%s failed on the %s%s: %s",
        guardrail.name,
        stage,
        ", and blocked it" if fail_closed else "",
        error,
    )


# the list view's cached pages are stale when the resources that it shows change. See smarter.apps.core.account.api.web.listview.
connect_listview_cache("Guardrail", "guardrail.Guardrail", "llmclient.LLMClientGuardrails", "proxy.ProxyGuardrails")
