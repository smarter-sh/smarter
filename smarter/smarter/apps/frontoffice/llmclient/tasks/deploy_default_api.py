"""
Celery tasks for deploying llmclient default API domains.

This module defines Celery tasks for deploying default API domains for llmclients, including the creation and verification of DNS A records, Kubernetes ingress manifests, and certificate issuance.

Main Tasks
----------

- deploy_default_api(llmclient_id, with_domain_verification=True):
    Creates a default domain A record for an llmclient, manages ingress and certificate resources, and optionally verifies the domain.

Signals
-------

- pre_deploy_default_api: Sent before deployment of the default API begins.
- post_deploy_default_api: Sent after deployment of the default API is completed.
- llmclient_deployed: Sent when the llmclient is successfully deployed.
- llmclient_deploy_failed: Sent when deployment fails.
- llmclient_dns_verification_initiated: Sent when DNS verification is initiated.
- llmclient_dns_verified: Sent when DNS verification succeeds.
- llmclient_dns_failed: Sent when DNS verification fails.
- llmclient_dns_verification_status_changed: Sent when DNS verification status changes.

Configuration
-------------

Celery task behavior (retries, backoff, queue) is controlled by `smarter_settings`.

Logging
-------

Task execution, resource creation, and deployment status are logged using the smarter logging library, with waffle switches for task and llmclient logging.

Usage
-----

Queue it with :func:`smarter.apps.frontoffice.llmclient.tasks.queue.queue_deploy_default_api`, never with ``.delay()`` (issue #1098):

    queue_deploy_default_api(llmclient)

Raises
------

LLMClient.DoesNotExist
    If the LLMClient with the given ID does not exist.
Exception
    Any exception during task execution will trigger a retry according to Celery settings.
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
    verify_domain,
)

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.TASK_LOGGING, SmarterWaffleSwitches.LLM_CLIENT_LOGGING]
)


# continue_default_api_deployment checks the ingress resources and certificate 10 minutes after
# the ingress is applied, and then every minute, for up to half an hour, without blocking a worker.
STAGE_CERTIFICATE = "certificate"
STAGE_DOMAIN = "domain"
CERTIFICATE_FIRST_CHECK_SECONDS = 600
CERTIFICATE_CHECK_INTERVAL = 60
CERTIFICATE_MAX_ATTEMPTS = 30


@app.task(
    name=f"{TASK_NAME_PREFIX}.deploy_default_api.deploy_default_api",
    autoretry_for=(Exception,),
    retry_backoff=smarter_settings.app_llmclient_tasks_celery_retry_backoff,
    max_retries=smarter_settings.app_llmclient_tasks_celery_max_retries,
    queue=smarter_settings.app_infrastructure_tasks_celery_task_queue,
)
def deploy_default_api(llmclient_id: int, with_domain_verification: bool = True):
    """
    Create a customer API default domain A record for an llmclient and manage deployment resources.

    This Celery task performs the following steps:

    1. Sends a pre-deploy signal for the llmclient API.
    2. Logs the deployment request.
    3. Retrieves the LLMClient instance by ID.
    4. Creates a DNS A record for the llmclient's default domain.
    5. Optionally creates and applies a Kubernetes ingress manifest for the domain.
    6. Hands off to ``continue_default_api_deployment``, which verifies the ingress resources and the
       certificate, and then the domain, if requested, and activates the llmclient. A certificate and
       a domain take minutes to hours to be ready, so it checks again later rather than waiting, and
       never blocks a worker.
    7. Sends post-deploy and deployment status signals.
    8. Notifies the account owner by email upon successful deployment.

    Parameters
    ----------
    llmclient_id : int
        The primary key of the LLMClient instance for which the default domain A record is being created.
    with_domain_verification : bool, optional
        Whether to perform domain verification after deployment. Default is True.

    Signals
    -------
    pre_deploy_default_api : django.dispatch.Signal
        Sent before deployment of the default API begins.
    post_deploy_default_api : django.dispatch.Signal
        Sent after deployment of the default API is completed.
    llmclient_deployed : django.dispatch.Signal
        Sent when the llmclient is successfully deployed.
    llmclient_deploy_failed : django.dispatch.Signal
        Sent when deployment fails.
    llmclient_dns_verification_initiated : django.dispatch.Signal
        Sent when DNS verification is initiated.
    llmclient_dns_verified : django.dispatch.Signal
        Sent when DNS verification succeeds.
    llmclient_dns_failed : django.dispatch.Signal
        Sent when DNS verification fails.
    llmclient_dns_verification_status_changed : django.dispatch.Signal
        Sent when DNS verification status changes.

    Raises
    ------
    LLMClient.DoesNotExist
        If the LLMClient with the given ID does not exist.
    Exception
        Any exception raised during the deployment process will trigger a retry according to Celery settings.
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


def _create_a_record(llmclient: LLMClient, domain_name: str, task_id: Optional[str]) -> None:
    """
    Create the A record of the llmclient's default domain, or verify that it exists.

    :param llmclient: The llmclient.
    :param domain_name: The llmclient's default domain.
    :param task_id: The id of the deploy_default_api task, for logging.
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
    Apply the ingress manifest of the llmclient's default domain, and queue the check of its certificate.

    :param llmclient: The llmclient.
    :param llmclient_id: The id of the llmclient, as deploy_default_api was given it.
    :param with_domain_verification: Whether to verify the llmclient's default domain.
    :param task_id: The id of the deploy_default_api task, for logging and signals.
    :param domain_name: The llmclient's default domain.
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
        llmclient.save(asynchronous=True)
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
        llmclient.save(asynchronous=True)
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
    Send the signals of a deployment that failed.

    :param llmclient_id: The id of the LLMClient.
    :param with_domain_verification: Whether the deployment verifies the llmclient's default domain.
    :param task_id: The id of the deploy_default_api task, for logging and signals.
    :param reason: Why the deployment failed. The receiver of ``llmclient_deploy_failed`` logs it.
    :param name: The LLMClient's name, when it was found.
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
    Continue an llmclient's deployment, which deploy_default_api began, without blocking a worker.

    Each run checks once, and if what it checks is not ready yet, it schedules itself to check
    again later, rather than sleeping:

    1. ``certificate``: that the ingress resources were created, and that the certificate was
       issued, every CERTIFICATE_CHECK_INTERVAL seconds, up to CERTIFICATE_MAX_ATTEMPTS times.
    2. ``domain``: if with_domain_verification, that the llmclient's default domain resolves,
       every VERIFY_DOMAIN_INTERVAL seconds, up to VERIFY_DOMAIN_MAX_ATTEMPTS times.

    It then marks the llmclient's domain verified, and notifies its account's primary contact.

    ``deployed`` is the owner's intent: whatever deploys an LLMClient (its broker, the api, the loader) sets it before
    the deployment begins, and an undeploy clears it. Each run reads it first, and stops if the LLMClient was
    undeployed since the deployment began (#1194), as :func:`~smarter.apps.frontoffice.llmclient.tasks.undeploy_default_api.undeploy_default_api` stops for an LLMClient that was
    deployed again. A deployment never sets it itself.

    :param llmclient_id: The id of the LLMClient.
    :param with_domain_verification: Whether to verify the llmclient's default domain.
    :param task_id: The id of the deploy_default_api task, for logging and signals.
    :param stage: ``certificate`` or ``domain``.
    :param attempt: The number of checks of the stage already made.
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

    llmclient.dns_verification_status = llmclient.DnsVerificationStatusChoices.VERIFIED
    llmclient.save(asynchronous=True)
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
    Name the ingress resources of a default domain that are not ready.

    :param ingress_verified: Whether the Ingress exists.
    :param certificate_verified: Whether the cert-manager Certificate exists, and was issued.
    :param secret_verified: Whether the TLS Secret exists.
    :returns: The resources that are not ready, separated by commas, e.g. ``Certificate, TLS Secret``.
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
    Check once that the llmclient's ingress resources were created, and that its certificate was issued.

    The ``certificate`` stage of :func:`continue_default_api_deployment`.

    :param llmclient: The llmclient.
    :param llmclient_id: The id of the llmclient.
    :param with_domain_verification: Whether to verify the llmclient's default domain.
    :param task_id: The id of the deploy_default_api task, for logging and signals.
    :param domain_name: The llmclient's default domain.
    :param attempt: The number of checks of the stage already made.
    :param check_again: Queues the next check: its parameters are the stage, the attempt and the countdown in seconds.
    :returns: True if the certificate was issued, and the deployment goes on to its domain; False if
        the check was queued again, or the deployment failed.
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
        llmclient.save(asynchronous=True)
        _deployment_failed(llmclient_id, with_domain_verification, task_id, reason=reason, name=llmclient.name)
        return False

    llmclient.tls_certificate_issuance_status = llmclient.TlsCertificateIssuanceStatusChoices.ISSUED
    llmclient.save(asynchronous=True)
    post_deploy_default_api.send(
        sender=deploy_default_api,
        llmclient_id=llmclient_id,
        with_domain_verification=with_domain_verification,
        outcome=f"all resources of {llmclient.name} were created at domain {domain_name}",
        task_id=task_id,
    )
    llmclient_deployed.send(sender=deploy_default_api, llmclient=llmclient, task_id=task_id)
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
    Check once that the llmclient's default domain resolves.

    The ``domain`` stage of :func:`continue_default_api_deployment`. Its first check marks the
    llmclient's domain as being verified.

    :param llmclient: The llmclient.
    :param llmclient_id: The id of the llmclient.
    :param with_domain_verification: Whether to verify the llmclient's default domain.
    :param task_id: The id of the deploy_default_api task, for logging and signals.
    :param domain_name: The llmclient's default domain.
    :param attempt: The number of checks of the stage already made.
    :param check_again: Queues the next check: its parameters are the stage, the attempt and the countdown in seconds.
    :returns: True if the domain resolves; False if the check was queued again, or the deployment failed.
    """
    if attempt == 0:
        llmclient.dns_verification_status = llmclient.DnsVerificationStatusChoices.VERIFYING
        llmclient.save(asynchronous=True)
        pre_verify_domain.send(sender=verify_domain, domain_name=domain_name, record_type="A", task_id=task_id)
        llmclient_dns_verification_initiated.send(
            sender=verify_domain, llmclient=llmclient, domain_name=domain_name, record_type="A", task_id=task_id
        )
    result = check_domain(
        infrastructure.dns.resolve_domain(domain_name), record_type="A", task_id=task_id, llmclient=llmclient
    )
    if result == DomainCheck.PENDING and attempt + 1 < VERIFY_DOMAIN_MAX_ATTEMPTS:
        check_again(STAGE_DOMAIN, attempt + 1, VERIFY_DOMAIN_INTERVAL)
        return False
    if result != DomainCheck.VERIFIED:
        llmclient_dns_failed.send(
            sender=verify_domain,
            llmclient=llmclient,
            domain_name=domain_name,
            record_type="A",
            reason=f"it doesn't resolve, so llmclient {llmclient.name} will not be deployed",
            task_id=task_id,
        )
        post_verify_domain.send(
            sender=verify_domain, domain_name=domain_name, record_type="A", verified=False, task_id=task_id
        )
        llmclient.dns_verification_status = llmclient.DnsVerificationStatusChoices.FAILED
        llmclient.save(asynchronous=True)
        _deployment_failed(
            llmclient_id,
            with_domain_verification,
            task_id,
            reason=f"its default domain {domain_name} doesn't resolve",
            name=llmclient.name,
        )
        return False
    post_verify_domain.send(
        sender=verify_domain, domain_name=domain_name, record_type="A", verified=True, task_id=task_id
    )
    return True
