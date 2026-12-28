"""
The deployment of an LLMClient on its default host, e.g. ``example.3141-5926-5359.api.example.com``.

Two Celery tasks share the work, because a certificate and a DNS record take from minutes to hours to become usable, and
a task that waited for them would occupy its worker:

1. :func:`deploy_default_api` creates the A record of the host and applies its Kubernetes ingress, which makes
   cert-manager request a TLS certificate.
2. :func:`continue_default_api_deployment` checks once whether the certificate is issued, and then whether the host
   resolves. If not, it queues itself to check again later. When both are ready, it marks the LLMClient's domain as
   verified, and emails the primary contact of its account.

``smarter_settings.app_llmclient_tasks_create_dns_record`` and
``smarter_settings.app_llmclient_tasks_create_ingress_manifest`` turn off the individual steps, for a cluster that
provides them in another way.

**Rules**

- Queue the tasks with :func:`~smarter.apps.frontoffice.llmclient.tasks.queue.queue_deploy_default_api` and
  :func:`~smarter.apps.frontoffice.llmclient.tasks.queue.queue_continue_default_api_deployment`, not with ``.delay()``.
- The tasks save an LLMClient with ``save(asynchronous=True)``, which sends no signals, so that saving it does not queue
  another deployment.
- ``LLMClient.deployed`` is the owner's intent. The tasks read it, and never set it.
- An exception makes Celery retry the task, as often as ``smarter_settings.app_llmclient_tasks_celery_max_retries``
  allows. A failure that a retry cannot repair ends the task, and sends ``llmclient_deploy_failed``.

The progress is announced with the signals of :mod:`smarter.apps.frontoffice.llmclient.signals`.
"""

from typing import Callable, Optional

from django.db import transaction

from smarter.apps.core.account.models import AccountContact
from smarter.apps.core.infrastructure.services import infrastructure, is_taskable
from smarter.apps.frontoffice.llmclient.const import TASK_NAME_PREFIX
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.signals import (
    llmclient_deploy_failed,
    llmclient_deployed,
    llmclient_dns_failed,
    llmclient_dns_verification_initiated,
    post_deploy_default_api,
    post_verify_domain,
    pre_deploy_default_api,
    pre_verify_domain,
)
from smarter.common.conf import smarter_settings
from smarter.common.exceptions import SmarterException
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.workers.celery import app

from .utils import apply_ingress_manifest
from .verify_domain import (
    VERIFY_DOMAIN_INTERVAL,
    VERIFY_DOMAIN_MAX_ATTEMPTS,
    DomainCheck,
    check_domain,
)

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.LLM_CLIENT_LOGGING]
)

STAGE_CERTIFICATE = "certificate"
"""The first stage of :func:`continue_default_api_deployment`: the ingress exists, and its certificate is issued."""

STAGE_DOMAIN = "domain"
"""The second stage of :func:`continue_default_api_deployment`: the default host resolves."""

CERTIFICATE_FIRST_CHECK_SECONDS = 600
"""How many seconds after the ingress is applied its new certificate is first checked."""

CERTIFICATE_CHECK_INTERVAL = 60
"""The number of seconds between two checks of a certificate."""

CERTIFICATE_MAX_ATTEMPTS = 30
"""How many times a certificate is checked before the deployment fails: about half an hour of checks."""


@app.task(
    name=f"{TASK_NAME_PREFIX}.deploy_default_api.deploy_default_api",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_infrastructure_tasks_celery_task_queue,
)
def deploy_default_api(llmclient_id: int, with_domain_verification: bool = True):
    """
    Create the A record and the ingress of an LLMClient's default host, and queue the rest of its deployment.

    The task locks the LLMClient's row while it creates the A record, so that an ``undeploy_default_api`` task that runs
    at the same time on another worker does not delete the record. It then does one of the following:

    - If the LLMClient is already deployed and its domain is verified, there is nothing more to do.
    - If the platform creates ingresses, it applies the ingress, and queues :func:`continue_default_api_deployment` to
      check the certificate.
    - Otherwise, it calls :func:`continue_default_api_deployment` directly, to verify the domain.

    It does nothing if the cloud provider or its DNS service is not ready
    (:func:`~smarter.apps.core.infrastructure.services.is_taskable`). An LLMClient that does not exist is a failed
    deployment, which is not retried.

    :param llmclient_id: The LLMClient's id.
    :param with_domain_verification: Whether to verify that the default host resolves before the deployment is complete.
    """
    if not is_taskable():
        return

    task_id = deploy_default_api.request.id
    llmclient: LLMClient

    pre_deploy_default_api.send(
        sender=deploy_default_api,
        llmclient_id=llmclient_id,
        with_domain_verification=with_domain_verification,
        task_id=task_id,
    )

    # an llmclient's deploy and undeploy tasks run on different workers, e.g. when a manifest is applied
    # and then deployed. Each locks the llmclient's row until its A record and state are consistent, so
    # that neither reads state that the other is about to change, nor destroys a record that the other
    # just created. See undeploy_default_api.
    with transaction.atomic():
        try:
            llmclient = LLMClient.objects.select_for_update().get(id=llmclient_id)
            logger.info("found llmclient %s for deployment task_id: %s", llmclient.name, task_id)
        except LLMClient.DoesNotExist:
            llmclient_deploy_failed.send(
                sender=deploy_default_api,
                llmclient_id=llmclient_id,
                with_domain_verification=with_domain_verification,
                reason="it was not found",
                task_id=task_id,
            )
            return None

        if not infrastructure.dns.ready:
            llmclient_deploy_failed.send(
                sender=deploy_default_api,
                llmclient_id=llmclient_id,
                with_domain_verification=with_domain_verification,
                name=llmclient.name,
                reason="the DNS service is not ready",
                task_id=task_id,
            )
            post_deploy_default_api.send(
                sender=deploy_default_api,
                llmclient_id=llmclient_id,
                with_domain_verification=with_domain_verification,
                outcome="not deployed: the DNS service is not ready",
                task_id=task_id,
            )
            return None

        domain_name = llmclient.default_host
        if smarter_settings.app_llmclient_tasks_create_dns_record:
            _create_a_record(llmclient, domain_name, task_id)
        already_deployed = (
            llmclient.deployed and llmclient.dns_verification_status == llmclient.DnsVerificationStatusChoices.VERIFIED
        )

    if already_deployed:
        post_deploy_default_api.send(
            sender=deploy_default_api,
            llmclient_id=llmclient_id,
            with_domain_verification=with_domain_verification,
            outcome=f"{llmclient.name} is already deployed and verified at domain {domain_name}. Nothing to do",
            task_id=task_id,
        )
        return

    # if we're running in Kubernetes then we should create an ingress manifest
    # for the customer API domain so that we can issue a certificate for it.
    if not smarter_settings.app_llmclient_tasks_create_ingress_manifest:
        logger.info(
            "llmclient_tasks_create_ingress_manifest is set to False. Skipping creation of ingress manifest for llmclient %s at domain %s task_id: %s",
            llmclient.name,
            domain_name,
            task_id,
        )
    else:
        _apply_ingress_and_continue(llmclient, llmclient_id, with_domain_verification, task_id, domain_name)
        return

    continue_default_api_deployment(llmclient_id, with_domain_verification, task_id=task_id, stage=STAGE_DOMAIN)


def _save_status(llmclient: LLMClient, field_name: str) -> None:
    """
    Save one status field of an LLMClient, and no other.

    A deployment takes minutes to hours, and its owner can change or undeploy the LLMClient in the meantime. Saving
    every field would overwrite those changes with the values that the task read before them.

    :param llmclient: The LLMClient.
    :param field_name: The name of the field, e.g. ``tls_certificate_issuance_status``.
    """
    llmclient.save(asynchronous=True, update_fields=[field_name, "updated_at"])


def _set_verified(llmclient: LLMClient) -> bool:
    """
    Set the DNS verification status of an LLMClient to ``Verified``, unless it was undeployed in the meantime.

    The row is locked, so that an ``undeploy_default_api`` task that runs at the same time resets the status after it
    is saved here, rather than before.

    :param llmclient: The LLMClient, whose status is updated too.
    :returns: False if the LLMClient is no longer deployed, or no longer exists.
    """
    with transaction.atomic():
        current = LLMClient.objects.select_for_update().filter(pk=llmclient.pk).first()
        if current is None or not current.deployed:
            return False
        llmclient.dns_verification_status = llmclient.DnsVerificationStatusChoices.VERIFIED
        _save_status(llmclient, "dns_verification_status")
    return True


def _create_a_record(llmclient: LLMClient, domain_name: str, task_id: Optional[str]) -> None:
    """
    Create the A record of an LLMClient's default host, if it does not exist, and log which was the case.

    :param llmclient: The LLMClient.
    :param domain_name: Its default host.
    :param task_id: The id of the ``deploy_default_api`` task, for the log.
    """
    _, created = infrastructure.dns.create_domain_a_record(
        hostname=domain_name, api_host_domain=llmclient.base_api_domain
    )
    if created:
        logger.info(
            "created A record for llmclient %s at domain %s task_id: %s",
            llmclient.name,
            domain_name,
            task_id,
        )
    else:
        logger.info(
            "verified the A record for llmclient %s at domain %s. task_id: %s",
            llmclient.name,
            domain_name,
            task_id,
        )


def _apply_ingress_and_continue(
    llmclient: LLMClient, llmclient_id: int, with_domain_verification: bool, task_id: Optional[str], domain_name: str
) -> None:
    """
    Apply the ingress of an LLMClient's default host, and queue the check of its certificate.

    A new certificate is first checked after :data:`CERTIFICATE_FIRST_CHECK_SECONDS`. One that was issued before, e.g.
    when an LLMClient is deployed again, is checked at once. If the ingress cannot be applied, the deployment fails, and
    the LLMClient's certificate status is set to ``Failed``.

    :param llmclient: The LLMClient.
    :param llmclient_id: The LLMClient's id.
    :param with_domain_verification: Whether the deployment verifies the default host.
    :param task_id: The id of the ``deploy_default_api`` task, for the log and the signals.
    :param domain_name: The LLMClient's default host.
    """
    from . import queue  # pylint: disable=import-outside-toplevel

    logger.info("verifying/creating ingress manifest for %s task_id: %s", domain_name, task_id)
    try:
        apply_ingress_manifest(domain_name)
    except SmarterException as e:
        logger.error(
            "failed to apply ingress manifest for llmclient %s at domain %s task_id: %s. Error: %s",
            llmclient.name,
            domain_name,
            task_id,
            str(e),
        )
        llmclient.tls_certificate_issuance_status = llmclient.TlsCertificateIssuanceStatusChoices.FAILED
        _save_status(llmclient, "tls_certificate_issuance_status")
        llmclient_deploy_failed.send(
            sender=deploy_default_api,
            llmclient_id=llmclient_id,
            with_domain_verification=with_domain_verification,
            name=llmclient.name,
            reason=f"the ingress manifest of {domain_name} could not be applied",
            task_id=task_id,
        )
        post_deploy_default_api.send(
            sender=deploy_default_api,
            llmclient_id=llmclient_id,
            with_domain_verification=with_domain_verification,
            task_id=task_id,
        )
        return

    if llmclient.tls_certificate_issuance_status != llmclient.TlsCertificateIssuanceStatusChoices.ISSUED:
        # move ourselves back to the first step in the process.
        llmclient.tls_certificate_issuance_status = llmclient.TlsCertificateIssuanceStatusChoices.REQUESTED
        _save_status(llmclient, "tls_certificate_issuance_status")
        # the certificate takes minutes to be issued. Rather than wait for it, which would block
        # this worker, continue_default_api_deployment verifies the ingress resources later.
        logger.info(
            "checking in %s seconds that the ingress resources were created and that the certificate was issued",
            CERTIFICATE_FIRST_CHECK_SECONDS,
        )
        queue.queue_continue_default_api_deployment(
            llmclient_id,
            with_domain_verification,
            task_id,
            STAGE_CERTIFICATE,
            countdown=CERTIFICATE_FIRST_CHECK_SECONDS,
        )
        return
    # the certificate was issued before, e.g. for a redeployment. kubectl takes seconds, so
    # its verification runs as its own task, rather than holding this worker for longer.
    queue.queue_continue_default_api_deployment(
        llmclient_id, with_domain_verification, task_id, STAGE_CERTIFICATE, countdown=0
    )


def _deployment_failed(
    llmclient_id: int,
    with_domain_verification: bool,
    task_id: Optional[str],
    reason: str,
    name: Optional[str] = None,
) -> None:
    """
    Send the signals of a failed deployment: ``llmclient_deploy_failed`` and ``post_deploy_default_api``.

    :param llmclient_id: The LLMClient's id.
    :param with_domain_verification: Whether the deployment verifies the default host.
    :param task_id: The id of the ``deploy_default_api`` task, for the log and the signals.
    :param reason: Why the deployment failed, which the receiver of ``llmclient_deploy_failed`` logs.
    :param name: The LLMClient's name, if it was found.
    """
    llmclient_deploy_failed.send(
        sender=deploy_default_api,
        llmclient_id=llmclient_id,
        with_domain_verification=with_domain_verification,
        name=name,
        reason=reason,
        task_id=task_id,
    )
    post_deploy_default_api.send(
        sender=deploy_default_api,
        llmclient_id=llmclient_id,
        with_domain_verification=with_domain_verification,
        task_id=task_id,
    )


@app.task(
    name=f"{TASK_NAME_PREFIX}.deploy_default_api.continue_default_api_deployment",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_infrastructure_tasks_celery_task_queue,
)
def continue_default_api_deployment(
    llmclient_id: int,
    with_domain_verification: bool = True,
    task_id: Optional[str] = None,
    stage: str = STAGE_CERTIFICATE,
    attempt: int = 0,
):
    """
    Continue the deployment that :func:`deploy_default_api` started, without occupying a worker.

    Each run makes one check of the current stage. If the result is not ready yet, the task queues itself to run again
    later:

    1. ``certificate``: the ingress exists and its certificate is issued. It is checked every
       :data:`CERTIFICATE_CHECK_INTERVAL` seconds, up to :data:`CERTIFICATE_MAX_ATTEMPTS` times.
    2. ``domain``, if ``with_domain_verification`` is True: the default host resolves. It is checked every
       :data:`~smarter.apps.frontoffice.llmclient.tasks.verify_domain.VERIFY_DOMAIN_INTERVAL` seconds, up to
       :data:`~smarter.apps.frontoffice.llmclient.tasks.verify_domain.VERIFY_DOMAIN_MAX_ATTEMPTS` times.

    When the stages are complete, the task sets the LLMClient's DNS verification status to ``Verified``, sends
    ``llmclient_deployed``, and emails the primary contact of its account.

    ``LLMClient.deployed`` is the owner's intent: the code that starts a deployment sets it, and undeploying clears it.
    Each run reads it first, and ends the deployment if the LLMClient was undeployed in the meantime. In the same way,
    :func:`~smarter.apps.frontoffice.llmclient.tasks.undeploy_default_api.undeploy_default_api` does nothing to an
    LLMClient that was deployed again.

    :param llmclient_id: The LLMClient's id.
    :param with_domain_verification: Whether to verify that the default host resolves.
    :param task_id: The id of the ``deploy_default_api`` task, for the log and the signals.
    :param stage: :data:`STAGE_CERTIFICATE` or :data:`STAGE_DOMAIN`.
    :param attempt: How many checks of the stage were already made.
    """
    if not is_taskable():
        return

    llmclient = LLMClient.objects.filter(id=llmclient_id).first()
    if not llmclient:
        logger.error("LLMClient %s not found. Nothing to do, returning. task_id: %s", llmclient_id, task_id)
        _deployment_failed(llmclient_id, with_domain_verification, task_id, reason="it was not found")
        return
    domain_name = llmclient.default_host
    if not llmclient.deployed:
        logger.info(
            "llmclient %s was undeployed since this deployment began. Nothing to do. task_id: %s",
            llmclient.name,
            task_id,
        )
        post_deploy_default_api.send(
            sender=deploy_default_api,
            llmclient_id=llmclient_id,
            with_domain_verification=with_domain_verification,
            outcome=f"{llmclient.name} was undeployed since this deployment began. Nothing to do",
            task_id=task_id,
        )
        return

    def check_again(next_stage: str, next_attempt: int, countdown: int) -> None:
        """
        Queue the next check of this deployment.

        :param next_stage: The stage to check.
        :param next_attempt: How many checks of the stage will have been made by then.
        :param countdown: The number of seconds to wait before the check.
        """
        from . import queue  # pylint: disable=import-outside-toplevel

        queue.queue_continue_default_api_deployment(
            llmclient_id,
            with_domain_verification,
            task_id,
            next_stage,
            countdown=countdown,
            attempt=next_attempt,
        )

    if stage == STAGE_CERTIFICATE:
        certificate_issued = _check_certificate(
            llmclient, llmclient_id, with_domain_verification, task_id, domain_name, attempt, check_again
        )
        if not certificate_issued:
            return
        stage, attempt = STAGE_DOMAIN, 0

    if with_domain_verification:
        domain_verified = _check_domain(
            llmclient, llmclient_id, with_domain_verification, task_id, domain_name, attempt, check_again
        )
        if not domain_verified:
            return

    if not _set_verified(llmclient):
        outcome = f"{llmclient.name} was undeployed during this deployment. Nothing to do"
        post_deploy_default_api.send(
            sender=deploy_default_api,
            llmclient_id=llmclient_id,
            with_domain_verification=with_domain_verification,
            outcome=outcome,
            task_id=task_id,
        )
        return
    llmclient_deployed.send(sender=deploy_default_api, llmclient=llmclient, task_id=task_id)

    # send an email to the account owner to notify them that the llmclient has been deployed
    subject = f"Your Smarter llmclient {llmclient.url} has been deployed"
    body = (
        f"Your llmclient, {llmclient.name}, has been deployed to {llmclient.url}. "
        f"It is now activated and able to respond to prompts.\n\n"
        f"If you also created a custom domain for your llmclient then you'll be separately notified once it has been verified. "
        f"If you have any questions, please contact {smarter_settings.platform_branding_support_email}."
    )
    AccountContact.send_email_to_primary_contact(
        account=llmclient.user_profile.cached_account, subject=subject, body=body
    )


def _not_ready_resources(ingress_verified: bool, certificate_verified: bool, secret_verified: bool) -> str:
    """
    Return the names of the ingress resources that are not ready, for an error message.

    :param ingress_verified: Whether the Ingress exists.
    :param certificate_verified: Whether the cert-manager Certificate exists and is issued.
    :param secret_verified: Whether the TLS Secret exists.
    :returns: The names, separated by commas, e.g. ``Certificate, TLS Secret``.
    """
    not_ready = []
    if not ingress_verified:
        not_ready.append("Ingress")
    if not certificate_verified:
        not_ready.append("Certificate")
    if not secret_verified:
        not_ready.append("TLS Secret")
    names = ", ".join(not_ready)
    return names


def _check_certificate(
    llmclient: LLMClient,
    llmclient_id: int,
    with_domain_verification: bool,
    task_id: Optional[str],
    domain_name: str,
    attempt: int,
    check_again: Callable[[str, int, int], None],
) -> bool:
    """
    Check once whether the ingress of an LLMClient's default host exists, and whether its certificate is issued.

    This is the ``certificate`` stage of :func:`continue_default_api_deployment`. When the certificate is issued, it
    saves the status, and sends ``post_deploy_default_api``. After the last attempt, it saves
    the status ``Failed``, and the deployment fails.

    :param llmclient: The LLMClient.
    :param llmclient_id: The LLMClient's id.
    :param with_domain_verification: Whether the deployment verifies the default host.
    :param task_id: The id of the ``deploy_default_api`` task, for the log and the signals.
    :param domain_name: The LLMClient's default host.
    :param attempt: How many checks of the stage were already made.
    :param check_again: Queues the next check. Its parameters are the stage, the attempt and the delay in seconds.
    :returns: True if the certificate is issued. False if another check was queued, or the deployment failed.
    """
    # verify that the ingress resources were created:
    ingress_verified, certificate_verified, secret_verified = infrastructure.kubernetes.verify_ingress_resources(
        hostname=domain_name, namespace=smarter_settings.environment_namespace, max_attempts=1
    )
    if not (ingress_verified and secret_verified and certificate_verified):
        if attempt + 1 < CERTIFICATE_MAX_ATTEMPTS:
            logger.info(
                "llmclient %s ingress resources are not ready. Check %s of %s. task_id: %s",
                domain_name,
                attempt + 1,
                CERTIFICATE_MAX_ATTEMPTS,
                task_id,
            )
            check_again(STAGE_CERTIFICATE, attempt + 1, CERTIFICATE_CHECK_INTERVAL)
            return False
        not_ready = _not_ready_resources(ingress_verified, certificate_verified, secret_verified)
        reason = f"its {not_ready} for {domain_name} were not ready after {CERTIFICATE_MAX_ATTEMPTS} checks"
        logger.error("llmclient %s (%s): %s. task_id: %s", llmclient.name, llmclient_id, reason, task_id)
        llmclient.tls_certificate_issuance_status = llmclient.TlsCertificateIssuanceStatusChoices.FAILED
        _save_status(llmclient, "tls_certificate_issuance_status")
        _deployment_failed(llmclient_id, with_domain_verification, task_id, reason=reason, name=llmclient.name)
        return False

    llmclient.tls_certificate_issuance_status = llmclient.TlsCertificateIssuanceStatusChoices.ISSUED
    _save_status(llmclient, "tls_certificate_issuance_status")
    post_deploy_default_api.send(
        sender=deploy_default_api,
        llmclient_id=llmclient_id,
        with_domain_verification=with_domain_verification,
        outcome=f"all resources of {llmclient.name} were created at domain {domain_name}",
        task_id=task_id,
    )
    return True


def _check_domain(
    llmclient: LLMClient,
    llmclient_id: int,
    with_domain_verification: bool,
    task_id: Optional[str],
    domain_name: str,
    attempt: int,
    check_again: Callable[[str, int, int], None],
) -> bool:
    """
    Check once whether the default host of an LLMClient resolves.

    This is the ``domain`` stage of :func:`continue_default_api_deployment`. The first check sets the LLMClient's DNS
    verification status to ``Verifying``. If the DNS record does not exist, or the host does not resolve after the last
    attempt, the status is set to ``Failed``, and the deployment fails.

    :param llmclient: The LLMClient.
    :param llmclient_id: The LLMClient's id.
    :param with_domain_verification: Whether the deployment verifies the default host, for the signals.
    :param task_id: The id of the ``deploy_default_api`` task, for the log and the signals.
    :param domain_name: The LLMClient's default host.
    :param attempt: How many checks of the stage were already made.
    :param check_again: Queues the next check. Its parameters are the stage, the attempt and the delay in seconds.
    :returns: True if the host resolves. False if another check was queued, or the deployment failed.
    """
    if attempt == 0:
        llmclient.dns_verification_status = llmclient.DnsVerificationStatusChoices.VERIFYING
        _save_status(llmclient, "dns_verification_status")
        pre_verify_domain.send(sender=check_domain, domain_name=domain_name, record_type="A", task_id=task_id)
        llmclient_dns_verification_initiated.send(
            sender=check_domain, llmclient=llmclient, domain_name=domain_name, record_type="A", task_id=task_id
        )
    result = check_domain(
        infrastructure.dns.resolve_domain(domain_name), record_type="A", task_id=task_id, llmclient=llmclient
    )
    if result == DomainCheck.PENDING and attempt + 1 < VERIFY_DOMAIN_MAX_ATTEMPTS:
        check_again(STAGE_DOMAIN, attempt + 1, VERIFY_DOMAIN_INTERVAL)
        return False
    if result != DomainCheck.VERIFIED:
        llmclient_dns_failed.send(
            sender=check_domain,
            llmclient=llmclient,
            domain_name=domain_name,
            record_type="A",
            reason=f"it doesn't resolve, so llmclient {llmclient.name} will not be deployed",
            task_id=task_id,
        )
        post_verify_domain.send(
            sender=check_domain, domain_name=domain_name, record_type="A", verified=False, task_id=task_id
        )
        llmclient.dns_verification_status = llmclient.DnsVerificationStatusChoices.FAILED
        _save_status(llmclient, "dns_verification_status")
        _deployment_failed(
            llmclient_id,
            with_domain_verification,
            task_id,
            reason=f"its default domain {domain_name} doesn't resolve",
            name=llmclient.name,
        )
        return False
    post_verify_domain.send(
        sender=check_domain, domain_name=domain_name, record_type="A", verified=True, task_id=task_id
    )
    return True
