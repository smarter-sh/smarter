"""
Record the requests that a Proxy forwards, refuses or cannot forward, for its usage reports.

:class:`~smarter.apps.proxy.services.ProxyForwarder` queues :func:`record_proxy_request` with
:func:`~smarter.apps.proxy.tasks.queue.queue_record_proxy_request` for every request, once it ends. The row is
written by a worker, as the request's charges are, so that the request never waits for it, and a failure never
fails the request.
"""

import uuid
from decimal import Decimal
from typing import Optional

from smarter.apps.account.models import UserProfile
from smarter.apps.account.models.charge import ChargeTypes
from smarter.apps.account.models.llm_prices import LLMPrices
from smarter.apps.proxy.const import TASK_NAME_PREFIX
from smarter.apps.proxy.models import Proxy, ProxyRequestRecord
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.drf.models import SmarterAuthToken
from smarter.workers.celery import app

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PROXY_LOGGING]
)

PATH_MAX_LENGTH = 255
"""The longest path that a record keeps.

A longer path is cut.
"""


@app.task(
    name=f"{TASK_NAME_PREFIX}.record_proxy_request",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_llmclient_tasks_celery_task_queue,
)
def record_proxy_request(
    proxy_id: int,
    user_profile_id: int,
    key_id: Optional[str],
    method: str,
    path: str,
    status: int,
    model: Optional[str],
    prompt_tokens: int,
    completion_tokens: int,
    total_tokens: int,
    elapsed_ms: int,
) -> Optional[int]:
    """
    Write a :class:`~smarter.apps.proxy.models.ProxyRequestRecord`, priced with.

    :class:`~smarter.apps.account.models.llm_prices.LLMPrices`, as the request's charges are.

    :param proxy_id: The Proxy's id.
    :param user_profile_id: The caller's UserProfile id.
    :param key_id: The key_id of the Smarter API key that sent the request, or None.
    :param method: The HTTP method.
    :param path: The path, relative to the Proxy's base URL.
    :param status: The provider's HTTP status, or the Proxy's own error status.
    :param model: The model that answered, or None.
    :param prompt_tokens: The prompt tokens that the provider reported.
    :param completion_tokens: The completion tokens that the provider reported.
    :param total_tokens: The total tokens that the provider reported.
    :param elapsed_ms: How long the request took, in milliseconds.
    :returns: The record's id, or None if the Proxy or the caller no longer exists.
    """
    proxy = Proxy.objects.filter(id=proxy_id).select_related("provider").first()
    if proxy is None:
        logger.warning("Proxy %s not found. Its request is not recorded.", proxy_id)
        return None
    user_profile = UserProfile.objects.filter(id=user_profile_id).select_related("user").first()
    if user_profile is None:
        logger.warning("UserProfile %s not found. Its request to Proxy %s is not recorded.", user_profile_id, proxy_id)
        return None
    key_name = ""
    if key_id:
        api_key = SmarterAuthToken.objects.filter(key_id=uuid.UUID(key_id)).first()
        if api_key is not None:
            key_name = api_key.name
    provider_name = None
    if proxy.provider_id:  # type: ignore[attr-defined]
        provider_name = proxy.provider.name
    cost = Decimal("0")
    if total_tokens:
        cost = LLMPrices.cost_of(
            charge_type=ChargeTypes.PROMPT_COMPLETION.value,
            provider=provider_name,
            model=model,
            total_tokens=total_tokens,
        )
    record = ProxyRequestRecord.objects.create(
        proxy=proxy,
        account_id=user_profile.account_id,  # type: ignore[attr-defined]
        user_profile=user_profile,
        username=user_profile.user.username,
        key_id=key_id,
        key_name=key_name,
        method=method,
        path=path[:PATH_MAX_LENGTH],
        status=status,
        model=model or "",
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        cost=cost,
        elapsed_ms=elapsed_ms,
    )
    logger.debug("recorded request %s to Proxy %s, status %s", record.pk, proxy.name, status)
    return record.pk
