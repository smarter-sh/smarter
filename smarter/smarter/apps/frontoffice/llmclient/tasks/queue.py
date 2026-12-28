"""
The functions that queue the llmclient app's Celery tasks.

Each task has one function here, and nothing calls ``<task>.delay()`` or ``<task>.apply_async()`` anywhere else: not the
receivers, the REST api, the management commands or other apps, and not a task that continues another or checks again
later. So this module shows what can queue a task, and a test can patch one place to keep its tasks from a real worker,
which has real credentials. :mod:`smarter.apps.backoffice.llmhost.tasks.queue` follows the same rule.

**How it works**

- A function reads what its task needs, and queues the task when the current transaction commits. The task therefore
  never runs before the row that it reads is committed, and a request that is rolled back queues nothing.
- Outside a transaction, e.g. in a management command or a worker, the task is queued immediately.
- The functions of the tasks that check again later have a ``countdown`` parameter, the number of seconds to wait.

This module imports every task's module, so a task that queues another imports this module inside the function that
needs it.
"""

from typing import Optional

from django.db import transaction

from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .create_llmclient_request import create_llmclient_request
from .delete_default_api import delete_default_api
from .deploy_custom_api import deploy_custom_api
from .deploy_default_api import continue_default_api_deployment, deploy_default_api
from .destroy_domain_a_record import destroy_domain_A_record
from .undeploy_default_api import undeploy_default_api
from .verify_domain import verify_domain

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.LLM_CLIENT_LOGGING]
)


def queue_deploy_default_api(llmclient: LLMClient) -> None:
    """
    Queue the deployment of an LLMClient on its default host.

    The receiver of ``llmclient_deploy`` calls it, and ``manage.py load_from_github`` calls it for an LLMClient that is
    deployed but whose domain was not verified. The task is
    :func:`~smarter.apps.frontoffice.llmclient.tasks.deploy_default_api.deploy_default_api`.

    :param llmclient: The LLMClient.
    """
    llmclient_id = llmclient.pk
    transaction.on_commit(lambda: deploy_default_api.delay(llmclient_id=llmclient_id))


def queue_continue_default_api_deployment(
    llmclient_id: int,
    with_domain_verification: bool,
    task_id: Optional[str],
    stage: str,
    countdown: float,
    attempt: int = 0,
) -> None:
    """
    Queue the next check of an LLMClient's deployment.

    :func:`~smarter.apps.frontoffice.llmclient.tasks.deploy_default_api.deploy_default_api` calls it after it has
    applied the ingress, and
    :func:`~smarter.apps.frontoffice.llmclient.tasks.deploy_default_api.continue_default_api_deployment`, the task that
    it queues, calls it to check again later.

    :param llmclient_id: The LLMClient's id.
    :param with_domain_verification: Whether the deployment verifies the default host.
    :param task_id: The id of the ``deploy_default_api`` task, for the log and the signals.
    :param stage: What to check: ``certificate`` or ``domain``.
    :param countdown: The number of seconds to wait before the check.
    :param attempt: How many checks of the stage were already made.
    """
    kwargs = {
        "llmclient_id": llmclient_id,
        "with_domain_verification": with_domain_verification,
        "task_id": task_id,
        "stage": stage,
        "attempt": attempt,
    }
    transaction.on_commit(lambda: continue_default_api_deployment.apply_async(kwargs=kwargs, countdown=countdown))


def queue_undeploy_default_api(llmclient: LLMClient) -> None:
    """
    Queue the removal of an LLMClient from its default host.

    The receiver of ``llmclient_undeploy`` and ``manage.py undeploy_llmclient`` call it. The task is
    :func:`~smarter.apps.frontoffice.llmclient.tasks.undeploy_default_api.undeploy_default_api`.

    :param llmclient: The LLMClient, which must already be saved as not deployed.
    """
    llmclient_id = llmclient.pk
    transaction.on_commit(lambda: undeploy_default_api.delay(llmclient_id=llmclient_id))


def queue_delete_default_api(llmclient: LLMClient) -> None:
    """
    Queue the deletion of the DNS record and the ingress of an LLMClient that is being deleted.

    The receiver of the LLMClient's ``pre_delete`` signal calls it. When the task runs, the LLMClient no longer exists,
    and neither does its account if both were deleted together, so the function reads the name, the account number and
    the URL now, and passes them to
    :func:`~smarter.apps.frontoffice.llmclient.tasks.delete_default_api.delete_default_api`.

    :param llmclient: The LLMClient that is about to be deleted.
    """
    # the task destroys the A record of the default host, which in local Docker differs from the host of the
    # default url.
    api_url = SmarterValidator.urlify(llmclient.default_host, environment=smarter_settings.environment)
    account_number = llmclient.user_profile.account.account_number  # type: ignore[union-attr]
    kwargs = {
        "name": llmclient.name,
        "account_number": account_number,
        "api_url": api_url,
    }
    transaction.on_commit(lambda: delete_default_api.delay(**kwargs))


def queue_deploy_custom_api(llmclient: LLMClient) -> bool:
    """
    Queue the deployment of an LLMClient on its custom host, if it has one.

    An LLMClient has a :attr:`~smarter.apps.frontoffice.llmclient.models.LLMClient.custom_host` when its custom domain
    is verified. Nothing is queued without one, or if the LLMClient is not deployed. Any of the three can happen last,
    so the function is called after each of them: by the receiver of ``llmclient_deployed``, by the receiver of
    ``custom_domain_verified``, and by the REST api's view that assigns a custom domain to an LLMClient. The task is
    :func:`~smarter.apps.frontoffice.llmclient.tasks.deploy_custom_api.deploy_custom_api`.

    :param llmclient: The LLMClient.
    :returns: True if the task was queued.
    """
    if not llmclient.deployed:
        logger.debug("LLMClient %s is not deployed, so it is not served on a custom host.", llmclient.name)
        return False
    custom_host = llmclient.custom_host
    if not custom_host:
        logger.debug("LLMClient %s has no verified custom domain, so it is not served on one.", llmclient.name)
        return False
    llmclient_id = llmclient.pk
    transaction.on_commit(lambda: deploy_custom_api.delay(llmclient_id=llmclient_id))
    return True


def queue_verify_domain(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    domain_name: str,
    record_type: str,
    llmclient_id: Optional[int],
    activate_llmclient: bool,
    hosted_zone_id: Optional[str],
    task_id: Optional[str],
    attempt: int,
    countdown: float,
) -> None:
    """
    Queue a check of a domain's DNS record.

    :func:`~smarter.apps.frontoffice.llmclient.tasks.verify_domain.verify_domain`, the task that it queues, calls it to
    check again later.

    :param domain_name: The domain.
    :param record_type: The type of the DNS record, e.g. ``A``.
    :param llmclient_id: The id of the LLMClient that the domain serves, if any.
    :param activate_llmclient: Whether to set ``LLMClient.deployed`` once the domain is verified.
    :param hosted_zone_id: The id of the DNS zone that contains the record, or None for that of the environment's api
        domain.
    :param task_id: The id of the first check's task, for the log and the signals.
    :param attempt: How many checks were already made.
    :param countdown: The number of seconds to wait before the check.
    """
    kwargs = {
        "domain_name": domain_name,
        "record_type": record_type,
        "llmclient_id": llmclient_id,
        "activate_llmclient": activate_llmclient,
        "hosted_zone_id": hosted_zone_id,
        "task_id": task_id,
        "attempt": attempt,
    }
    transaction.on_commit(lambda: verify_domain.apply_async(kwargs=kwargs, countdown=countdown))


def queue_destroy_domain_A_record(hostname: str) -> None:  # pylint: disable=invalid-name
    """
    Queue the deletion of a host's A record from the DNS zone of the environment's api domain.

    The llmhost app calls it, in :func:`smarter.apps.backoffice.llmhost.tasks.dns.destroy_dns_record`, for the host of
    an LLMHost's ingress. The task is
    :func:`~smarter.apps.frontoffice.llmclient.tasks.destroy_domain_a_record.destroy_domain_A_record`.

    :param hostname: The host, e.g. ``llama.3141-5926-5359.api.example.com``.
    """
    api_host_domain = smarter_settings.environment_api_domain
    transaction.on_commit(lambda: destroy_domain_A_record.delay(hostname=hostname, api_host_domain=api_host_domain))


def queue_llmclient_request(llmclient: LLMClient, request_data: Optional[SmarterDictType]) -> bool:
    """
    Queue the task that records a request to an LLMClient, if the request has a body.

    The receiver of ``llmclient_called`` calls it. A request without a body, such as a ``GET`` to a route that only
    accepts ``POST``, contains nothing to record. The task is
    :func:`~smarter.apps.frontoffice.llmclient.tasks.create_llmclient_request.create_llmclient_request`.

    :param llmclient: The LLMClient that was called.
    :param request_data: The request's body, or None.
    :returns: True if the task was queued.
    """
    if not request_data:
        logger.debug("%s received a request without a body. Nothing to record.", llmclient.hostname)
        return False
    llmclient_id = llmclient.pk
    transaction.on_commit(lambda: create_llmclient_request.delay(llmclient_id, request_data))
    return True


__all__ = [
    "queue_continue_default_api_deployment",
    "queue_delete_default_api",
    "queue_deploy_custom_api",
    "queue_deploy_default_api",
    "queue_destroy_domain_A_record",
    "queue_llmclient_request",
    "queue_undeploy_default_api",
    "queue_verify_domain",
]
