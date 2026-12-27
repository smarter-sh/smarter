# pylint: disable=W0613
"""
Celery tasks that record charges, aggregate them and enforce budgets.

- :func:`create_charge` records what one LLM call or other use of a resource cost. It is queued by
  :func:`~smarter.apps.core.account.tasks.queue.queue_create_charge`.
- :func:`aggregate_records` adds the charges up into totals by hour. Celery Beat sends it.
- :func:`evaluate_budget_constraints` locks the resources whose budget is exceeded, and removes expired locks. Celery
  Beat sends it.

No other code may queue these tasks, e.g. with ``.delay()`` (ADR-030, rule 10).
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
    Record a charge against a resource, and calculate its cost if the caller doesn't supply it.

    :func:`~smarter.apps.core.account.tasks.queue.queue_create_charge` queues the task, once for each resource that a
    request is charged to. All arguments are keyword arguments.

    If saving the charge fails, e.g. because a required value is missing, the error is logged and the charge is lost:
    the task doesn't raise the error, so Celery doesn't retry it. An error in calculating the cost is retried, with a
    backoff and a maximum number of retries from the settings.

    **Keyword arguments**

    - ``resource_locator``: the record locator of the resource that is charged. Required.
    - ``charge_type``: the type of the charge, e.g. ``prompt_completion``. Required.
    - ``prompt_tokens``, ``completion_tokens`` and ``total_tokens``: the numbers of tokens. Required.
    - ``total_cost``: the cost in US dollars, if the caller knows it, e.g. that of compute. Otherwise it is calculated
      from the tokens and :class:`~smarter.apps.core.account.models.LLMPrices`.
    - ``provider``: the LLM provider's name, to price the tokens unless ``priced_as`` is given.
    - ``priced_as``: the name of the provider whose prices apply, e.g. a vendor's for a Provider without prices of its
      own (:func:`smarter.apps.backoffice.provider.pricing.priced_provider_name`).
    - ``model``: the LLM's name, to price the tokens. The charge stores it.
    - ``journal_key``: the key of the journal entry of the request that caused the charge.

    :param args: Unused.
    :param kwargs: The values of the charge, listed above.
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
    Add up the charges that aren't aggregated yet into totals by hour.

    It calls :func:`~smarter.apps.core.account.models.charge.aggregate_charges`.

    Celery Beat sends the task every hour, by its name (:mod:`smarter.workers.celerybeat`).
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
    Remove expired resource locks, and evaluate every budget that is attached to a resource.

    Celery Beat sends the task every hour, so that a budget starts again soon after its billing period ends, even if
    nothing was charged since.

    :returns: The number of locked resources.
    """
    retval = evaluate_budgets()
    logger.info("%s resources are locked by a budget.", retval)
    return retval


__all__ = ["aggregate_records", "create_charge", "evaluate_budget_constraints"]
