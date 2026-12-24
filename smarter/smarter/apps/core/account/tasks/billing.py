# pylint: disable=W0613
"""
Celery tasks that record and aggregate charges, and enforce budgets.

Each is queued by a function of :mod:`smarter.apps.core.account.tasks.queue`, never with ``.delay()`` (ADR-030, rule 10),
or sent by Celery Beat.
"""

from decimal import Decimal

from smarter.apps.core.account.const import TASK_NAME_PREFIX
from smarter.apps.core.account.models.budget import evaluate_budgets
from smarter.apps.core.account.models.charge import Charge, aggregate_charges
from smarter.apps.core.account.models.llm_prices import LLMPrices
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import required
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.ACCOUNT_LOGGING]
)


@app.task(
    name=f"{TASK_NAME_PREFIX}.create_charge",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def create_charge(*args, **kwargs):
    """
    Create a charge record for a user or account.

    This task is automatically retried on failure, with backoff and maximum retries configured via Celery settings.

    :param resource_locator: String. The TimestampedModel.resource_locator of the resource that this charge is associated with.
    :param charge_type: String, optional. The type of charge (e.g., usage, subscription).
    :param prompt_tokens: Integer, optional. Number of prompt tokens used.
    :param completion_tokens: Integer, optional. Number of completion tokens used.
    :param total_tokens: Integer, optional. Total number of tokens used.
    :param total_cost: Decimal or str, optional. The cost in USD, if the caller knows it, e.g. of compute.
    :param provider: String, optional. The LLM provider's name, to price the tokens with LLMPrices unless
        ``priced_as`` is given.
    :param priced_as: String, optional. The provider name whose LLMPrices price the tokens, e.g. a vendor's for a
        Provider without prices of its own (:func:`smarter.apps.backoffice.provider.pricing.priced_provider_name`).
    :param model: String, optional. The LLM's name, to price the tokens with LLMPrices. The charge keeps it.
    :param journal_key: String, optional. The key of the journal entry of the request that made the charge.

    Queued by :func:`~smarter.apps.core.account.tasks.queue.queue_create_charge`.
    """

    resource_locator = kwargs.get("resource_locator")
    charge_type = kwargs.get("charge_type")
    prompt_tokens = kwargs.get("prompt_tokens")
    completion_tokens = kwargs.get("completion_tokens")
    total_tokens = kwargs.get("total_tokens")
    total_cost = kwargs.get("total_cost")
    model = kwargs.get("model") or ""
    journal_key = kwargs.get("journal_key")
    if total_cost is None:
        total_cost = LLMPrices.cost_of(
            charge_type=charge_type,
            provider=kwargs.get("priced_as") or kwargs.get("provider"),
            model=kwargs.get("model"),
            total_tokens=total_tokens or 0,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )

    logger.debug(
        ". resource_locator %s, charge_type %s, prompt_tokens %s, completion_tokens %s, total_tokens %s",
        resource_locator,
        charge_type,
        prompt_tokens,
        completion_tokens,
        total_tokens,
    )

    try:
        # a missing value fails the charge, as the database's NOT NULL did before: it's logged below.
        Charge.objects.create(
            resource_locator=required(resource_locator, "resource_locator"),
            charge_type=required(charge_type, "charge_type"),
            completion_tokens=required(completion_tokens, "completion_tokens"),
            prompt_tokens=required(prompt_tokens, "prompt_tokens"),
            total_tokens=required(total_tokens, "total_tokens"),
            total_cost=Decimal(str(total_cost)),
            model=model[:255],
            journal_key=journal_key,
        )
    # pylint: disable=W0703
    except Exception as e:
        logger.error("error creating charge: %s", e)


@app.task(
    name=f"{TASK_NAME_PREFIX}.aggregate_records",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def aggregate_records():
    """
    Top-level Celery task for aggregating charge records.

    This task triggers the aggregation of daily billing records by calling
    :func:`aggregate_charges`. It is typically scheduled via Celery Beat.

    Celery Beat sends it, by its name (``smarter.workers.celerybeat``).
    """

    logger.info("aggregating the charges")

    aggregate_charges()


@app.task(
    name=f"{TASK_NAME_PREFIX}.evaluate_budget_constraints",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def evaluate_budget_constraints() -> int:
    """
    Top-level Celery task for enforcing budgets.

    Removes expired resource locks and re-evaluates every budget attached to a resource, so that
    budgets roll over at the end of their billing period. Scheduled hourly via Celery Beat.

    :returns: The number of locked resources.
    """
    retval = evaluate_budgets()
    logger.info("%s resources are locked by a budget.", retval)
    return retval


__all__ = ["aggregate_records", "create_charge", "evaluate_budget_constraints"]
