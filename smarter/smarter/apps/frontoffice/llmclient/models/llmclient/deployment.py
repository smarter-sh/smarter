"""The part of the LLMClient model that tracks its deployment: its DNS record, TLS certificate and signals."""

from typing import Optional

from django.db import models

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

from .urls import LLMClientUrls

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_CLIENT_LOGGING])


class LLMClientDeployment(LLMClientUrls):
    """
    The status of the LLMClient's deployment, and the signals that are sent when a saved change affects it.

    The deployment itself is carried out by the Celery tasks of :mod:`smarter.apps.frontoffice.llmclient.tasks`, which
    record their progress in :attr:`dns_verification_status` and :attr:`tls_certificate_issuance_status`.
    """

    # pylint: disable=C0115
    class Meta:
        abstract = True

    class DnsVerificationStatusChoices(models.TextChoices):
        """
        The status of the verification that the LLMClient's domain resolves.

        The deployment tasks set it.
        """

        VERIFYING = "Verifying", "Verifying"
        """The deployment has begun to check whether the domain resolves."""

        NOT_VERIFIED = "Not Verified", "Not Verified"
        """The domain hasn't been checked, or the LLMClient was undeployed.

        This is the default.
        """

        VERIFIED = "Verified", "Verified"
        """The domain resolves."""

        FAILED = "Failed", "Failed"
        """The domain didn't resolve, and the deployment stopped."""

    class TlsCertificateIssuanceStatusChoices(models.TextChoices):
        """
        The status of the TLS certificate of the LLMClient's host.

        The deployment tasks set it.
        """

        NO_CERTIFICATE = "No Certificate", "No Certificate"
        """No certificate has been requested.

        This is the default.
        """

        REQUESTED = "Requested", "Requested"
        """The ingress was created, and its certificate hasn't been issued yet."""

        ISSUED = "Issued", "Issued"
        """The certificate was issued."""

        FAILED = "Failed", "Failed"
        """The ingress couldn't be created, or its resources weren't ready in time, and the deployment stopped."""

    #: The status of the verification that the LLMClient's domain resolves, which the deployment tasks set.
    #: Example: "Verified"
    dns_verification_status = models.CharField(
        max_length=255,
        default=DnsVerificationStatusChoices.NOT_VERIFIED,
        blank=True,
        null=True,
        choices=DnsVerificationStatusChoices,
    )

    #: The status of the TLS certificate of the LLMClient's host, which the deployment tasks set.
    #: Example: "Issued"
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
        Whether the LLMClient can answer at its :attr:`url`.

        An LLMClient whose url is that of its sandbox, i.e. one that isn't deployed, is always ready. A deployed one is
        ready once its domain is verified and its TLS certificate is issued.

        Web console pages read the property on every request, so it logs why it is False at DEBUG only. A caller for
        which that is a failure, e.g. a request to a deployed host, must log it at the appropriate level.

        :returns: True if the LLMClient is ready.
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
        Send the signals of a change of the DNS verification status, if it changed.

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
        Save the LLMClient, and send the signals that deploy or undeploy it if :attr:`deployed` changed.

        A change of the DNS verification status sends its own signals, before the save. The deployment signals follow
        the save, because the task that they queue needs the LLMClient's id.

        :param args: Passed to the base class's method.
        :param asynchronous: Whether to save without validating the host or sending signals. The deployment tasks set
            it, because they send the signals themselves.
        :param kwargs: Passed to the base class's method.
        :raises SmarterValueError: If :attr:`hostname` isn't a valid domain.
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
