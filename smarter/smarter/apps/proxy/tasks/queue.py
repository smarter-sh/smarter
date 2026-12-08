"""
The one place that queues the proxy app's Celery tasks.

Every task of the app is queued by a function of this module, never by ``<task>.delay()`` or
``<task>.apply_async()`` anywhere else (ADR-030, rule 10, issue #1098). Each function queues its task once the
current transaction commits, so that a task never runs before the row it reads is committed, and a request that
rolls back queues nothing. Outside a transaction the task is queued at once.
"""

from typing import TYPE_CHECKING, Optional

from django.db import transaction

from smarter.apps.account.models import UserProfile
from smarter.apps.proxy.models import Proxy
from smarter.apps.proxy.tasks.reports.usage import record_proxy_request
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.drf.models import SmarterAuthToken

from .custom_host import delete_custom_host, deploy_custom_host

if TYPE_CHECKING:
    from smarter.apps.proxy.services import Usage

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PROXY_LOGGING]
)


def queue_deploy_custom_host(proxy: Proxy) -> bool:
    """
    Queue :func:`~smarter.apps.proxy.tasks.custom_host.deploy_custom_host`, which serves the Proxy on its custom host.

    A Proxy is served on its custom host once its custom domain is verified, i.e. when it has a
    :attr:`~smarter.apps.proxy.models.Proxy.custom_host`. Otherwise nothing is queued.

    :param proxy: The Proxy.
    :returns: True if the task was queued, False if the Proxy has no verified custom domain.
    """
    if not proxy.custom_host:
        logger.debug("Proxy %s has no verified custom domain, so it is not served on one.", proxy.name)
        return False
    proxy_id = proxy.pk
    transaction.on_commit(lambda: deploy_custom_host.delay(proxy_id=proxy_id))
    return True


def queue_delete_custom_host(hostname: str, zone_id: str) -> None:
    """
    Queue :func:`~smarter.apps.proxy.tasks.custom_host.delete_custom_host`, which stops serving a custom host.

    :param hostname: The custom host that a Proxy no longer has, e.g. ``openai.llm.example.com``.
    :param zone_id: The id of the custom domain's DNS zone, or an empty string if it has none.
    """
    transaction.on_commit(lambda: delete_custom_host.delay(hostname=hostname, zone_id=zone_id))


def queue_record_proxy_request(
    proxy: Proxy,
    user_profile: UserProfile,
    api_key: Optional[SmarterAuthToken],
    method: str,
    path: str,
    status: int,
    usage: Optional["Usage"],
    elapsed: float,
) -> None:
    """
    Queue :func:`~smarter.apps.proxy.tasks.reports.usage.record_proxy_request`, which records a request for the Proxy's usage.

    reports.

    :param proxy: The Proxy.
    :param user_profile: The caller.
    :param api_key: The Smarter API key that sent the request, or None, e.g. for the web console.
    :param method: The HTTP method.
    :param path: The path, relative to the Proxy's base URL.
    :param status: The provider's HTTP status, or the Proxy's own error status.
    :param usage: The token usage that the provider reported, or None.
    :param elapsed: How long the request took, in seconds.
    """
    key_id = None
    if api_key is not None:
        key_id = str(api_key.key_id)
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    model = None
    if usage is not None:
        prompt_tokens = usage.prompt_tokens
        completion_tokens = usage.completion_tokens
        total_tokens = usage.total_tokens
        model = usage.model
    kwargs = {
        "proxy_id": proxy.pk,
        "user_profile_id": user_profile.pk,
        "key_id": key_id,
        "method": method,
        "path": path,
        "status": status,
        "model": model,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "elapsed_ms": int(elapsed * 1000),
    }
    transaction.on_commit(lambda: record_proxy_request.delay(**kwargs))


__all__ = ["queue_delete_custom_host", "queue_deploy_custom_host", "queue_record_proxy_request"]
