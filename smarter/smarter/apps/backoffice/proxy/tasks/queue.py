"""
The one place that queues the proxy app's Celery tasks.

Every task of the app is queued by a function of this module, never by ``<task>.delay()`` or
``<task>.apply_async()`` anywhere else (ADR-030, rule 10, issue #1098). Each function queues its task once the
current transaction commits, so that a task never runs before the row it reads is committed, and a request that
rolls back queues nothing. Outside a transaction the task is queued at once.
"""

from django.db import transaction

from smarter.apps.backoffice.proxy.models import Proxy
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .custom_host import delete_custom_host, deploy_custom_host

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.PROXY_LOGGING]
)


def queue_deploy_custom_host(proxy: Proxy) -> bool:
    """
    Queue the task that serves a Proxy on its custom host.

    The task is :func:`~smarter.apps.backoffice.proxy.tasks.custom_host.deploy_custom_host`. A Proxy is served on its
    custom host once its custom domain is verified, i.e. when it has a
    :attr:`~smarter.apps.backoffice.proxy.models.Proxy.custom_host`. Otherwise nothing is queued.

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
    Queue the task that stops serving a custom host.

    The task is :func:`~smarter.apps.backoffice.proxy.tasks.custom_host.delete_custom_host`.

    :param hostname: The custom host that a Proxy no longer has, e.g. ``openai.llm.example.com``.
    :param zone_id: The id of the custom domain's DNS zone, or an empty string if it has none.
    """
    transaction.on_commit(lambda: delete_custom_host.delay(hostname=hostname, zone_id=zone_id))


__all__ = ["queue_delete_custom_host", "queue_deploy_custom_host"]
