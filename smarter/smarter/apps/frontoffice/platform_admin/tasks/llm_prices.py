"""
Celery tasks that keep the LLM prices up to date.

Each is queued by a function of :mod:`smarter.apps.backoffice.api.tasks.queue`, never with ``.delay()`` (ADR-030, rule 10),
or sent by Celery Beat.
"""

from smarter.apps.frontoffice.platform_admin.const import TASK_NAME_PREFIX
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.ACCOUNT_LOGGING]
)


@app.task(name=f"{TASK_NAME_PREFIX}.check_llm_prices", queue=smarter_settings.app_llmclient_tasks_celery_task_queue)
def check_llm_prices() -> int:
    """
    Top-level Celery task for keeping the LLM prices up to date, from the providers' pricing pages.

    Calls :func:`smarter.apps.frontoffice.platform_admin.pricing.checker.check_llm_prices`, which the Smarter LLM Price
    Checker, an LLMClient, does. Scheduled every week via Celery Beat. It isn't retried: a page or a
    price that fails is kept as it was, and checked again the next week.

    :returns: How many models' prices changed.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.frontoffice.platform_admin.pricing.checker import (
        check_llm_prices as check_prices,
    )

    results = check_prices()
    changed = 0
    for result in results:
        changed += result.changed
    logger.info("checked the LLM prices of %s pricing pages, and %s changed.", len(results), changed)
    return changed


__all__ = ["check_llm_prices"]
