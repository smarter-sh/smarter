"""
The certificate service: TLS certificates that a cloud provider issues after it validates the domain with DNS.

A certificate authority issues a certificate only to someone who controls the domain. The provider asks for proof in the
form of DNS records with values that it chooses. This module requests the certificate, creates the records and reports
the status, in the same way for every cloud.

The certificates of the hosts that Smarter serves, such as those of LLMClients, come from cert-manager in the Kubernetes
cluster, not from this service.

**What it provides**

- :class:`CertificateService`: the operations, available as
  :data:`smarter.apps.core.infrastructure.services.infrastructure` ``.certificates``. A provider implements only the
  primitives, the abstract methods whose names begin with an underscore. See
  :class:`~smarter.apps.core.infrastructure.providers.aws.certificates.ACMCertificateService`.
- :class:`Certificate`: the provider-independent description of a certificate.

**How it works**

.. code-block:: python

    certificates = infrastructure.certificates

    # 1. Request the certificate. Its status is PENDING_VALIDATION.
    certificate_id, requested = certificates.get_or_create_certificate("example.com")

    # 2. Wait for the provider to choose the validation records, and create them in the domain's zone.
    certificates.create_validation_records(certificate_id)

    # 3. The provider finds the records, provided that the domain is delegated to the zone, and issues the certificate.
    certificates.is_issued(certificate_id)

The records are created with a :class:`~smarter.apps.core.infrastructure.services.dns.DNSService`, which is normally
that of the same provider, but can be another's.

A Celery task must not sleep, so it passes ``max_attempts=1`` to the methods that wait, and schedules itself again
(ADR-030, rule 2).
"""

import time
from abc import abstractmethod
from dataclasses import dataclass, field
from typing import Optional

from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from ..const import CertificateStatus, InfrastructureServiceNames
from ..exceptions import (
    CertificateNotFoundError,
    CertificateServiceError,
    CertificateTimeoutError,
)
from .base import InfrastructureService
from .dns import DNSRecord, DNSService, normalize_name

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.INFRASTRUCTURE_LOGGING])

RESOURCE_TYPE_CERTIFICATE = "certificate"
VALIDATION_RECORD_TTL = 300


@dataclass
class Certificate:
    """
    A TLS certificate: the proof, shown to every browser, that a server really belongs to the domain in its address.

    A browser displays an address such as ``https://example.com`` without a warning only if the server has a certificate
    for the domain. A certificate authority issues it after the owner of the domain has proved the control of it, here
    by publishing DNS records that the authority chose. An instance describes a certificate independently of the cloud
    provider that manages it. It does not contain the certificate itself or its private key.

    The provider's implementation creates an instance each time that a certificate is read, so it is a snapshot: to
    follow the validation, read the certificate again with :meth:`CertificateService.get_certificate`.

    **Fields**

    - ``id``: the provider's id, e.g. the ARN of an ACM certificate. Every method of the service that refers to an
      existing certificate requires it.
    - ``domain_name``: the one domain that the certificate covers.
    - ``status``: a :class:`~smarter.apps.core.infrastructure.const.CertificateStatus`, e.g. ``PENDING_VALIDATION``.
    - ``validation_records``: the DNS records that prove control of the domain. The list is empty for a few seconds
      after the certificate is requested, until the provider has generated them.
    """

    id: str
    """The provider's id of the certificate, e.g. an AWS ACM certificate ARN."""

    domain_name: str
    """The certificate's domain, e.g. ``example.com``."""

    status: str
    """See :class:`~smarter.apps.core.infrastructure.const.CertificateStatus`."""

    validation_records: list[DNSRecord] = field(default_factory=list)
    """The DNS records that prove control of the domain, once the provider has generated them."""

    @property
    def is_issued(self) -> bool:
        """Whether the provider has validated the domain and issued the certificate."""
        return self.status == CertificateStatus.ISSUED


class CertificateService(InfrastructureService):
    """
    The certificate authority of a cloud, from which the platform obtains TLS certificates.

    The process has three steps. The platform requests a certificate for a domain with
    :meth:`get_or_create_certificate`. It publishes the DNS records that the provider asks for with
    :meth:`create_validation_records`. The provider then finds the records and issues the certificate, which
    :meth:`is_issued` reports.

    The cloud provider creates the service, and :data:`smarter.apps.core.infrastructure.services.infrastructure`
    ``.certificates`` returns it.

    A subclass implements the primitives ``_find_certificate_id()``, ``_request_certificate()``,
    ``_describe_certificate()`` and ``_delete_certificate()``. The operations call them, send the resource signals and
    translate the errors. A subclass whose provider bills for certificates also sets :attr:`billable_certificates`.

    :param provider_name: The name of the provider, e.g. ``aws``.
    :param dns: The DNS service in which the validation records are created.
    """

    service_name = InfrastructureServiceNames.CERTIFICATES
    error_class = CertificateServiceError

    billable_certificates: bool = False
    """Whether the provider bills for certificates.

    AWS ACM's public certificates are free.
    """

    validation_wait_attempts: int = 120
    """
    The maximum number of times to look for the validation records of a new certificate.

    After the last one, :class:`CertificateTimeoutError` is raised.
    """

    validation_wait_seconds: float = 5
    """The time between two attempts, in seconds.

    A provider usually generates the records within seconds.
    """

    def __init__(self, provider_name: str, dns: DNSService, *args, **kwargs):
        super().__init__(provider_name, *args, **kwargs)
        self.dns = dns

    # --------------------------------------------------------------------------
    # primitives, which a provider implements
    # --------------------------------------------------------------------------
    @abstractmethod
    def _find_certificate_id(self, domain_name: str) -> Optional[str]:
        """
        Return the id of the certificate of a domain.

        :param domain_name: The certificate's domain.
        :returns: The id, or None if the domain has no certificate.
        """

    @abstractmethod
    def _request_certificate(self, domain_name: str) -> str:
        """
        Request a certificate that is validated with DNS, for one domain and without a wildcard.

        :param domain_name: The certificate's domain.
        :returns: The provider's id of the new certificate.
        """

    @abstractmethod
    def _describe_certificate(self, certificate_id: str) -> Optional[Certificate]:
        """
        Read a certificate from the provider.

        :param certificate_id: The provider's id of the certificate.
        :returns: The certificate, or None if it does not exist.
        """

    @abstractmethod
    def _delete_certificate(self, certificate_id: str) -> None:
        """
        Delete a certificate.

        :param certificate_id: The provider's id of the certificate.
        """

    def _sleep(self, seconds: float) -> None:
        """
        Wait between two attempts.

        Tests override the method, so that they do not wait.

        :param seconds: The duration, in seconds.
        """
        time.sleep(seconds)

    # --------------------------------------------------------------------------
    # operations
    # --------------------------------------------------------------------------
    def get_certificate_id(self, domain_name: str) -> Optional[str]:
        """
        Return the id of a domain's certificate.

        :param domain_name: The certificate's domain, e.g. ``example.com``.
        :returns: The id, or None if the domain has no certificate.
        """
        self.require_ready()
        with self.operation("get_certificate_id"):
            return self._find_certificate_id(domain_name)

    def get_certificate(self, certificate_id: str) -> Certificate:
        """
        Return a certificate.

        :param certificate_id: The provider's id of the certificate.
        :returns: The current state of the certificate.
        :raises InfrastructureNotReadyError: If the service is not ready.
        :raises CertificateNotFoundError: If the certificate does not exist.
        """
        self.require_ready()
        with self.operation("get_certificate"):
            certificate = self._describe_certificate(certificate_id)
        if certificate is None:
            raise CertificateNotFoundError(f"Certificate {certificate_id} does not exist.")
        return certificate

    def get_or_create_certificate(self, domain_name: str) -> tuple[str, bool]:
        """
        Return the id of a domain's certificate, and request the certificate if the domain has none.

        The certificate covers the domain only, e.g. ``example.com``, and never a wildcard such as ``*.example.com``. A
        new certificate is not issued until its validation records exist (:meth:`create_validation_records`).

        An issued certificate also proves that the domain is delegated to the platform's DNS zone, because the provider
        can read the validation record only through that delegation.

        :param domain_name: The certificate's domain.
        :returns: The certificate's id, and whether it was requested by this call.
        :raises CertificateServiceError: If the provider rejects the request.
        """
        certificate_id = self.get_certificate_id(domain_name)
        if certificate_id:
            return certificate_id, False
        resource = self.creating_resource(
            RESOURCE_TYPE_CERTIFICATE, normalize_name(domain_name), billable=self.billable_certificates
        )
        with self.operation("request_certificate"):
            certificate_id = self._request_certificate(domain_name)
        self.created_resource(resource, resource_id=certificate_id)
        return certificate_id, True

    def wait_for_validation_records(self, certificate_id: str, max_attempts: Optional[int] = None) -> Certificate:
        """
        Return a certificate once the provider has generated its validation records.

        :param certificate_id: The provider's id of the certificate.
        :param max_attempts: The number of times to read the certificate, :attr:`validation_wait_seconds` apart. The
            default is :attr:`validation_wait_attempts`, which suits a management command. A Celery task passes 1, so
            that it never sleeps, and schedules itself to check again (ADR-030, rule 2).
        :returns: The certificate, with its validation records.
        :raises CertificateTimeoutError: If the provider does not generate the records in time.
        :raises CertificateNotFoundError: If the certificate still does not exist at the last attempt.
        """
        attempts = max_attempts or self.validation_wait_attempts
        for attempt in range(1, attempts + 1):
            try:
                certificate = self.get_certificate(certificate_id)
                if certificate.validation_records:
                    return certificate
            except CertificateNotFoundError:
                # a new certificate can take a few seconds to exist.
                if attempt >= attempts:
                    raise
            if attempt < attempts:
                self._sleep(self.validation_wait_seconds)
        raise CertificateTimeoutError(f"Timed out waiting for the validation records of certificate {certificate_id}.")

    def create_validation_records(self, certificate_id: str, max_attempts: Optional[int] = None) -> list[DNSRecord]:
        """
        Create the DNS records that validate a certificate, in the zone of its domain.

        The zone is created if it does not exist, which is billable in most clouds. The provider can read the records
        only once the domain is delegated to the zone. The method is idempotent: a record that already exists is not
        created again.

        :param certificate_id: The provider's id of the certificate.
        :param max_attempts: The maximum number of attempts of each wait: for the provider to generate the records
            (:meth:`wait_for_validation_records`), and for each record to appear in the zone
            (:meth:`~smarter.apps.core.infrastructure.services.dns.DNSService.get_or_create_record`). By default, each
            wait has its own maximum. A Celery task passes 1.
        :returns: The validation records.
        :raises CertificateTimeoutError: If the provider does not generate the records in time.
        :raises DNSRecordTimeoutError: If a record does not appear in the zone in time.
        """
        certificate = self.wait_for_validation_records(certificate_id, max_attempts=max_attempts)
        zone, _ = self.dns.get_or_create_zone(certificate.domain_name)
        records: list[DNSRecord] = []
        seen: set[tuple[str, str]] = set()
        for wanted in certificate.validation_records:
            # a provider can list one record more than once, e.g. for a domain and its
            # wildcard, on a certificate that names both.
            if (wanted.name, wanted.type) in seen:
                continue
            seen.add((wanted.name, wanted.type))
            record, _ = self.dns.get_or_create_record(
                zone_id=zone.id,
                name=wanted.name,
                record_type=wanted.type,
                ttl=VALIDATION_RECORD_TTL,
                values=wanted.values,
                max_attempts=max_attempts,
            )
            records.append(record)
        return records

    def certificate_status(self, certificate_id: str) -> str:
        """
        Return the current status of a certificate.

        :param certificate_id: The provider's id of the certificate.
        :returns: The status, e.g. ``PENDING_VALIDATION`` or ``ISSUED``. See
            :class:`~smarter.apps.core.infrastructure.const.CertificateStatus`.
        :raises CertificateNotFoundError: If the certificate does not exist.
        """
        return self.get_certificate(certificate_id).status

    def is_issued(self, certificate_id: str) -> bool:
        """
        Return whether a certificate is issued, i.e. the provider has validated its domain.

        :param certificate_id: The provider's id of the certificate.
        :returns: True if the certificate is issued.
        :raises CertificateNotFoundError: If the certificate does not exist.
        """
        return self.certificate_status(certificate_id) == CertificateStatus.ISSUED

    def delete_certificate(self, certificate_id: str) -> bool:
        """
        Delete a certificate.

        :param certificate_id: The provider's id of the certificate.
        :returns: True if it was deleted, False if it did not exist.
        """
        self.require_ready()
        with self.operation("get_certificate"):
            certificate = self._describe_certificate(certificate_id)
        if certificate is None:
            return False
        resource = self.destroying_resource(
            RESOURCE_TYPE_CERTIFICATE, certificate.domain_name, certificate_id, billable=self.billable_certificates
        )
        with self.operation("delete_certificate"):
            self._delete_certificate(certificate_id)
        self.destroyed_resource(resource)
        return True


__all__ = ["Certificate", "CertificateService"]
