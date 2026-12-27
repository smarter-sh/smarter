"""
The functions that queue the account app's Celery tasks, which are the only way to queue them.

If tasks were queued with ``.delay()`` from many places, each place would have to remember the checks and the
transaction handling, and tests would have many functions to patch. All callers therefore use this module: the web
console's api, the REST api, the harness and the proxy (ADR-030, rule 10, issue #1098). A test patches it to keep tasks
from reaching a real worker. The exception is Celery Beat, which sends the scheduled tasks by name.

**How it works**

Each function does the following:

1. It checks what can be checked immediately, so that the caller receives the error. For example,
   :func:`queue_create_data_export` refuses a sixth export in 24 hours.
2. It saves the row that the task needs, if any.
3. It queues the task when the current transaction commits, so that the worker finds the row. Outside a transaction, the
   task is queued at once.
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
    Queue the task that records a charge, :func:`~smarter.apps.core.account.tasks.billing.create_charge`.

    The harness (:class:`~smarter.apps.backoffice.harness.base.charges.ProviderCharges`) and
    :func:`~smarter.apps.core.account.billing.model_calls.charge_model_call` call it, once for each resource that a
    request is charged to. The check of a Provider's model calls it for the Provider alone. The function checks nothing,
    because the callers decide what is charged.

    :param resource_locator: The record locator of the resource that is charged, e.g. an account's.
    :param charge_type: The type of charge, e.g. ``prompt_completion``.
    :param prompt_tokens: The number of tokens in the prompt.
    :param completion_tokens: The number of tokens in the completion.
    :param total_tokens: The total number of tokens.
    :param provider: The LLM provider's name, to price the tokens with ``LLMPrices`` unless ``priced_as`` is given.
    :param model: The LLM's name, to price the tokens with ``LLMPrices``. The charge stores it.
    :param journal_key: The key of the journal entry of the request that caused the charge. The default is that of the
        current :func:`~smarter.apps.core.journal.context.journal_context`, or None if there is none or the journal is
        off.
    :param priced_as: The name of the provider whose ``LLMPrices`` apply, if not ``provider``'s own.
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
    Start a data export for a user, unless one is already in progress.

    Download My Data calls it, from the web console and from the REST api. It saves the export's row, queues
    :func:`~smarter.apps.core.account.tasks.data_exports.create_data_export` for when the transaction commits, and sends
    the ``data_export_started`` signal.

    :param user: The user.
    :returns: The export, and True if it was started now, or False if it was already in progress.
    :raises DataExportStartRefusedError: If the user has no email address, or has started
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
