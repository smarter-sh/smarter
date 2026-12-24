"""
The one place that queues the account app's Celery tasks.

Every task of the app is queued by a function of this module, never by ``<task>.delay()`` or
``<task>.apply_async()`` anywhere else: not by the web console's apis, not by the other apps that charge for what
they do, the provider's chat and the proxy, and not by the tasks themselves (ADR-030, rule 10, issue #1098). So this
module is where to look for what queues a task, and the one place that a test patches so that nothing reaches a
real worker. Celery Beat sends the account's scheduled tasks by their names.

Each function checks, with reads alone, what can be checked now, so that a mistake is an error to its caller,
records what it queued, e.g. a data export's row, and queues the task once the current transaction commits, so that
the worker finds the row. Outside a transaction, the task is queued at once.
"""

from typing import Optional

from django.db import transaction
from django.utils.translation import gettext as _

from smarter.apps.core.account.data_export.export import (
    DATA_EXPORTS_PER_DAY,
    DataExportStartRefusedError,
    exports_started_today,
    latest_data_export,
)
from smarter.apps.core.account.models import DataExport, User
from smarter.apps.core.account.signals import data_export_started
from smarter.apps.core.journal.context import current_journal_key
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .billing import create_charge
from .data_exports import create_data_export

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.ACCOUNT_LOGGING]
)


def queue_create_charge(  # pylint: disable=too-many-arguments
    resource_locator: str,
    charge_type: str,
    prompt_tokens: int,
    completion_tokens: int,
    total_tokens: int,
    *,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    journal_key: Optional[str] = None,
    priced_as: Optional[str] = None,
) -> None:
    """
    Queue :func:`~smarter.apps.core.account.tasks.billing.create_charge`, which records a charge against a resource.

    The harness (:class:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.charges.ProviderCharges`) and the
    proxy (:func:`smarter.apps.backoffice.proxy.services.record_charges`) call it, once for each resource that a request is
    charged to. It is a record, so there is nothing to check: the callers decide what is charged.

    :param resource_locator: The record locator of the resource that is charged, e.g. an account's.
    :param charge_type: The kind of charge, e.g. ``prompt_completion``.
    :param prompt_tokens: The prompt's tokens.
    :param completion_tokens: The completion's tokens.
    :param total_tokens: All of the tokens.
    :param provider: The LLM provider's name, to price the tokens with ``LLMPrices`` unless ``priced_as`` is given.
    :param model: The LLM's name, to price the tokens with ``LLMPrices``, which the charge keeps.
    :param journal_key: The key of the journal entry of the request that made the charge. By default, the current
        :func:`~smarter.apps.core.journal.context.journal_context`'s, or None outside one or while the journal is off.
    :param priced_as: The provider name whose ``LLMPrices`` price the tokens, if not ``provider``'s.
    """
    if journal_key is None:
        journal_key = current_journal_key()
    kwargs = {
        "resource_locator": resource_locator,
        "charge_type": charge_type,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "provider": provider,
        "model": model,
        "journal_key": journal_key,
        "priced_as": priced_as,
    }
    transaction.on_commit(lambda: create_charge.delay(**kwargs))


def queue_create_data_export(user: User) -> tuple[DataExport, bool]:
    """
    Start a data export for the user, unless one is already in progress, and queue :func:`~smarter.apps.core.account.tasks.data_exports.create_data_export`.

    The web console's and the api's Download My Data call it. The task is queued once the export's row is committed,
    so that the worker finds it.

    :param user: The user.
    :returns: The export, and True if it was started now, or False if one was already in progress.
    :raises DataExportStartRefusedError: If the user has no email address, or started
        :data:`~smarter.apps.core.account.data_export.export.DATA_EXPORTS_PER_DAY` exports in the last 24 hours.
    """
    latest = latest_data_export(user)
    if latest is not None and latest.is_in_progress:
        logger.info("export %s of user_id=%s is in progress", latest.pk, user.pk)
        return latest, False
    if not user.email:
        raise DataExportStartRefusedError(_("Your account has no email address to send the download link to."))
    if exports_started_today(user) >= DATA_EXPORTS_PER_DAY:
        message = _("You can download your data %(count)s times a day. Please try again tomorrow.") % {
            "count": DATA_EXPORTS_PER_DAY
        }
        raise DataExportStartRefusedError(message)

    export = DataExport.objects.create(user=user)
    export_id = export.pk
    transaction.on_commit(lambda: create_data_export.delay(export_id))
    data_export_started.send(sender=DataExport, export=export)
    return export, True


__all__ = ["queue_create_charge", "queue_create_data_export"]
