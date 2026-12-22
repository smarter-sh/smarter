"""The deployment of an LLMClient: its DNS record, its TLS certificate, and the signals that start each step."""

from typing import Optional

from django.db import models

from smarter.apps.frontoffice.llmclient.models.llmclient.urls import LLMClientUrls
from smarter.apps.frontoffice.llmclient.signals import (
    llmclient_deploy,
    llmclient_deploy_failed,
    llmclient_deploy_status_changed,
    llmclient_dns_failed,
    llmclient_dns_verification_initiated,
    llmclient_dns_verification_status_changed,
    llmclient_dns_verified,
    llmclient_undeploy,
)
from smarter.lib import logging
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle.switches import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


class LLMClientDeployment(LLMClientUrls):
    """The state of the LLMClient's deployment, and the signals that saving it sends."""

    # pylint: disable=C0115
    class Meta:
        abstract = True

    class DnsVerificationStatusChoices(models.TextChoices):
        """
        DNS Verification Status Choices for LLMClient Custom Domains.

        This is managed by the asynchronous LLMClient deployment process.
        """

        VERIFYING = "Verifying", "Verifying"
        NOT_VERIFIED = "Not Verified", "Not Verified"
        VERIFIED = "Verified", "Verified"
        FAILED = "Failed", "Failed"

    class TlsCertificateIssuanceStatusChoices(models.TextChoices):
        """
        TLS Certificate Issuance Status Choices for LLMClient Custom Domains.

        This is managed by the asynchronous LLMClient deployment process.
        """

        NO_CERTIFICATE = "No Certificate", "No Certificate"
        REQUESTED = "Requested", "Requested"
        ISSUED = "Issued", "Issued"
        FAILED = "Failed", "Failed"

    # : The DNS verification status of the LLMClient's custom domain. This is part of the deployment process and is managed by
    # : the asynchronous LLMClient deployment workflow.
    # : Example: "Verified"
    dns_verification_status = models.CharField(
        max_length=255,
        default=DnsVerificationStatusChoices.NOT_VERIFIED,
        blank=True,
        null=True,
        choices=DnsVerificationStatusChoices,
    )

    # : The TLS certificate issuance status of the LLMClient's custom domain. This is part of the deployment process and is managed by
    # : the asynchronous LLMClient deployment workflow.
    # : Example: "Issued"
    tls_certificate_issuance_status = models.CharField(
        max_length=255,
        default=TlsCertificateIssuanceStatusChoices.NO_CERTIFICATE,
        blank=True,
        null=True,
        choices=TlsCertificateIssuanceStatusChoices,
    )

    @property
    def ready(self) -> bool:
        """
        The readiness status of the LLMClient.

        A LLMClient is ready if it is its in sandbox mode, or, if it is:

        - deployed
        - has a verified DNS A record
        - has a valid, issued tls certificate.

        Reading it is not an event: a new LLMClient is never ready until it is deployed, and web console pages
        read it on every request. So it logs why it is False at DEBUG only. A caller for whom "not ready" is a
        failure, e.g. a request to a deployed host, logs it at the level that fits.

        :returns: readiness status
        :rtype: bool
        """
        if isinstance(self.url, str) and self.mode(self.url) == self.Modes.SANDBOX:
            return True

        if self.dns_verification_status != self.DnsVerificationStatusChoices.VERIFIED:
            logger.debug(
                "LLMClient %s is not ready. DNS verification status is %s",
                self.rfc1034_compliant_name,
                self.dns_verification_status,
            )
            return False

        if self.tls_certificate_issuance_status != self.TlsCertificateIssuanceStatusChoices.ISSUED:
            logger.debug(
                "LLMClient %s is not ready. TLS certificate issuance status is %s",
                self.rfc1034_compliant_name,
                self.tls_certificate_issuance_status,
            )
            return False

        if not self.deployed:
            logger.debug("LLMClient %s is not ready. It is not deployed.", self.rfc1034_compliant_name)
            return False

        return True

    def _send_dns_signals(self, previous_status: Optional[str]) -> None:
        """
        Send the signals of a change of the DNS verification status.

        :param previous_status: The status in the database, before this save.
        """
        if self.dns_verification_status == previous_status:
            return
        llmclient_dns_verification_status_changed.send(sender=self.__class__, llmclient=self)
        llmclient_deploy_status_changed.send(sender=self.__class__, llmclient=self)
        if self.dns_verification_status == self.DnsVerificationStatusChoices.VERIFYING:
            llmclient_dns_verification_initiated.send(sender=self.__class__, llmclient=self)
        if self.dns_verification_status == self.DnsVerificationStatusChoices.VERIFIED:
            llmclient_dns_verified.send(sender=self.__class__, llmclient=self)
        if self.dns_verification_status == self.DnsVerificationStatusChoices.FAILED:
            llmclient_dns_failed.send(sender=self.__class__, llmclient=self)
            llmclient_deploy_failed.send(sender=self.__class__, llmclient=self)

    def save(self, *args, asynchronous=False, **kwargs):
        """
        Override save() to validate domain and send signals on status changes.

        :raises SmarterValueError: If invalid hostname is provided.

        :args: Positional arguments for the save method.
        :asynchronous: If True, skips signal sending for asynchronous operations.
        :kwargs: Keyword arguments for the save method.
        :returns: None
        """
        logger.debug("called for LLMClient id: %s %s", self.pk, self.default_host)
        if asynchronous:
            logger.debug(
                "running in asynchronous mode for LLMClient id: %s. Skipping signal sending.",
                self.pk,
            )
            super().save(*args, **kwargs)
            return
        is_new = self.pk is None
        SmarterValidator.validate_domain(self.hostname)
        should_deploy = False
        should_undeploy = False
        if is_new:
            # the deploy task is queued with the LLMClient's id, which a new LLMClient has only once it is
            # saved, so llmclient_deploy is sent after the save, below (#1167).
            if self.deployed:
                should_deploy = True
        else:
            try:
                orig = type(self).objects.get(id=self.pk)
            except type(self).DoesNotExist:
                logger.error("could not find original LLMClient with id: %s", self.pk)
                return super().save(*args, **kwargs)

            self._send_dns_signals(orig.dns_verification_status)
            if self.deployed and not orig.deployed:
                should_deploy = True
            if not self.deployed and orig.deployed:
                should_undeploy = True
        super().save(*args, **kwargs)
        if should_deploy:
            llmclient_deploy.send(sender=self.__class__, llmclient=self)
        if should_undeploy:
            llmclient_undeploy.send(sender=self.__class__, llmclient=self)


__all__ = ["LLMClientDeployment"]
