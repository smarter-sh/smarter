"""
The one place that queues the llmclient app's Celery tasks.

Every task of the app is queued by a function of this module, never by ``<task>.delay()`` or
``<task>.apply_async()`` anywhere else: not by the receivers that see an LLMClient's state change, the
REST api, the management commands or other apps, and not by the tasks themselves when
one continues another, or checks again later (issue #1098, as :mod:`smarter.apps.backoffice.llmhost.tasks.queue` does). So
this module is where to look for what queues a task, and the one place that a test patches so that nothing
reaches a real worker, which holds real credentials.

Each function reads what its task needs now, and queues the task once the current transaction commits, so that a
task never runs before the row it reads is committed, and a request that rolls back queues nothing. Outside a
transaction, e.g. in a management command or in a worker, the task is queued at once. A function whose task
checks again later takes a ``countdown``, the seconds to wait before it runs.

The task modules import this module inside the function that queues, because this module imports each of them.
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
    Queue :func:`~smarter.apps.frontoffice.llmclient.tasks.deploy_default_api.deploy_default_api`, which deploys the LLMClient on its default host.

    The ``llmclient_deploy`` receiver calls it, and ``manage.py load_from_github`` for a deployed LLMClient whose
    domain never verified.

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
    Queue :func:`~smarter.apps.frontoffice.llmclient.tasks.deploy_default_api.continue_default_api_deployment`, the next check of a deployment.

    :func:`~smarter.apps.frontoffice.llmclient.tasks.deploy_default_api.deploy_default_api` calls it once it has applied the
    ingress, and the continuation calls it to check again later, rather than block a worker while a certificate is
    issued.

    :param llmclient_id: The LLMClient's id.
    :param with_domain_verification: Whether the deployment verifies the domain.
    :param task_id: The id of the deployment's first task, for the log.
    :param stage: What the check checks, e.g. ``certificate``.
    :param countdown: Seconds to wait before the check.
    :param attempt: How many checks of this stage came before.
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
    Queue :func:`~smarter.apps.frontoffice.llmclient.tasks.undeploy_default_api.undeploy_default_api`, which takes the LLMClient off its default host.

    The ``llmclient_undeploy`` receiver and ``manage.py undeploy_llmclient`` call it.

    :param llmclient: The LLMClient.
    """
    llmclient_id = llmclient.pk
    transaction.on_commit(lambda: undeploy_default_api.delay(llmclient_id=llmclient_id))


def queue_delete_default_api(llmclient: LLMClient) -> None:
    """
    Queue :func:`~smarter.apps.frontoffice.llmclient.tasks.delete_default_api.delete_default_api`, which deletes an LLMClient's default api.

    The LLMClient's ``pre_delete`` receiver calls it. The task is given the LLMClient's name, its account number
    and its default api's url, read now, because the LLMClient may be deleted with its account, which then no
    longer exists when the task runs. It is queued when the deletion commits, so that a deletion that is rolled
    back deletes no resources.

    :param llmclient: The LLMClient, about to be deleted.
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
    Queue :func:`~smarter.apps.frontoffice.llmclient.tasks.deploy_custom_api.deploy_custom_api`, which serves the LLMClient on its custom host.

    An LLMClient is served on its custom host when it is deployed and its custom domain is verified, which is when
    it has a :attr:`~smarter.apps.frontoffice.llmclient.models.LLMClient.custom_host`. Otherwise nothing is queued. The
    ``llmclient_deployed`` receiver calls it once an LLMClient is deployed, the api view that gives an LLMClient a
    custom domain, and the ``custom_domain_verified`` receiver once the domain
    verifies.

    :param llmclient: The LLMClient.
    :returns: True if the task was queued, False if the LLMClient isn't deployed or has no verified custom domain.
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
    Queue :func:`~smarter.apps.frontoffice.llmclient.tasks.verify_domain.verify_domain`, to check a domain's record again.

    The task calls it while the record hasn't propagated yet.

    :param domain_name: The domain whose record is checked.
    :param record_type: The record's type, e.g. ``A``.
    :param llmclient_id: The id of the LLMClient that the domain serves, if any.
    :param activate_llmclient: Whether to activate the LLMClient once the record resolves.
    :param hosted_zone_id: The id of the domain's hosted zone.
    :param task_id: The id of the first check's task, for the log.
    :param attempt: How many checks came before.
    :param countdown: Seconds to wait before it runs.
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
    Queue :func:`~smarter.apps.frontoffice.llmclient.tasks.destroy_domain_a_record.destroy_domain_A_record`, which deletes a host's A record.

    The llmhost app calls it, from :func:`smarter.apps.backoffice.llmhost.tasks.dns.destroy_dns_record`, for the host of an
    LLMHost's default Ingress, in the environment's api domain.

    :param hostname: The host whose A record is deleted, e.g. ``llama.3141-5926-5359.api.example.com``.
    """
    api_host_domain = smarter_settings.environment_api_domain
    transaction.on_commit(lambda: destroy_domain_A_record.delay(hostname=hostname, api_host_domain=api_host_domain))


def queue_llmclient_request(llmclient: LLMClient, request_data: Optional[SmarterDictType]) -> bool:
    """
    Queue :func:`~smarter.apps.frontoffice.llmclient.tasks.create_llmclient_request.create_llmclient_request`, which records a call to an LLMClient.

    The ``llmclient_called`` receiver calls it. A call without a body, e.g. a ``GET`` to a route that only accepts
    ``POST``, has nothing to record, so nothing is queued.

    :param llmclient: The LLMClient that was called.
    :param request_data: The request's body, or None.
    :returns: True if the task was queued, False if the request has no body.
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
