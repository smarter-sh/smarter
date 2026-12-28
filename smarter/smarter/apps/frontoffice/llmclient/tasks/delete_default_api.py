"""
The task that deletes the DNS record and the Kubernetes ingress of a deleted LLMClient.

Deleting an LLMClient removes its row from the database, but not the resources that serve its default host. The app's
``pre_delete`` receiver queues :func:`delete_default_api` for them, with
:func:`~smarter.apps.frontoffice.llmclient.tasks.queue.queue_delete_default_api`. The task gets the LLMClient's name,
account number and URL as arguments, because neither the LLMClient nor its account need exist when it runs.
"""

from typing import Optional
from urllib.parse import urlparse

from smarter.apps.core.account.models import Account
from smarter.apps.core.infrastructure.services import infrastructure, is_taskable
from smarter.apps.frontoffice.llmclient.const import TASK_NAME_PREFIX
from smarter.apps.frontoffice.llmclient.signals import (
    post_delete_default_api,
    pre_delete_default_api,
)
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

from .destroy_domain_a_record import destroy_domain_A_record

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.LLM_CLIENT_LOGGING]
)


def _account_number_from_hostname(hostname: str) -> Optional[str]:
    """
    Return the account number in a default host, e.g. ``example.3141-5926-5359.alpha.api.example.com``.

    :param hostname: The host, ``<llmclient>.<account number>.<api domain>``.
    :returns: The account number, or None if the second label is not an account number.
    """
    labels = hostname.split(".")
    if len(labels) < 3 or not SmarterValidator.is_valid_account_number(labels[1]):
        return None
    return labels[1]


def _is_default_api_hostname(hostname: str, account_number: Optional[str]) -> bool:
    """
    Return whether a host has the form of a default host of an account's LLMClient.

    :param hostname: The host.
    :param account_number: The number of the account, or None if it is unknown.
    :returns: True if the second label of the host is the account number.
    """
    return bool(account_number) and _account_number_from_hostname(hostname) == account_number


@app.task(
    name=f"{TASK_NAME_PREFIX}.delete_default_api.delete_default_api",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_infrastructure_tasks_celery_task_queue,
)
def delete_default_api(
    name: str,
    api_url: str,
    account_number: Optional[str] = None,
    account_id: Optional[int] = None,
):
    """
    Delete the A record, ingress, TLS certificate and secret of an LLMClient's default host.

    If the URL is not that of a default host of the account, the task logs an error and deletes nothing, so that it
    cannot delete the resources of another host. Resources that could not be deleted are logged, and are not retried. An
    exception makes Celery retry the task.

    :param name: The LLMClient's name, for the log and the signals.
    :param api_url: The URL of the default host, e.g. ``https://example.3141-5926-5359.alpha.api.example.com/``.
    :param account_number: The number of the account that owned the LLMClient. If it is missing, it is read from the
        account of ``account_id``, or else from the host.
    :param account_id: Deprecated: the id of the account, which tasks that were queued by earlier versions pass.
    """

    if not is_taskable():
        return

    hostname = urlparse(api_url).netloc
    if account_number is None and account_id is not None:
        try:
            account_number = Account.get_cached_object(pk=account_id).account_number  # type: ignore[union-attr]
        except Account.DoesNotExist:
            logger.warning(
                "account %s no longer exists. Using the account number of the api url %s.",
                account_id,
                api_url,
            )
    account_number = account_number or _account_number_from_hostname(hostname)
    if not _is_default_api_hostname(hostname, account_number):
        # not retried: a retry can't make the url valid.
        logger.error(
            "%s is not the default api url of an llmclient of account %s. Nothing was deleted.",
            api_url,
            account_number,
        )
        return

    task_id = delete_default_api.request.id
    pre_delete_default_api.send(
        sender=delete_default_api, url=api_url, account_number=account_number, name=name, task_id=task_id
    )

    destroy_domain_A_record(hostname=hostname, api_host_domain=smarter_settings.environment_api_domain, task_id=task_id)
    ingress_deleted, certificate_deleted, secret_delete = infrastructure.kubernetes.delete_ingress_resources(
        hostname=hostname, namespace=smarter_settings.environment_namespace
    )
    if ingress_deleted and certificate_deleted and secret_delete:
        logger.info(
            "llmclient %s account: %s name: %s all resources successfully deleted task_id: %s",
            api_url,
            account_number,
            name,
            task_id,
        )
    else:
        logger.error(
            "llmclient %s account: %s name: %s one or more resources were not deleted task_id: %s",
            api_url,
            account_number,
            name,
            task_id,
        )
    post_delete_default_api.send(
        sender=delete_default_api, url=api_url, account_number=account_number, name=name, task_id=task_id
    )
