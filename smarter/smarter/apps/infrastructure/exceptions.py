"""
Exceptions of the infrastructure app.

The platform catches these, never a cloud provider's own exceptions: each provider translates
its SDK's errors into them.
"""

from smarter.common.exceptions import SmarterException


class SmarterInfrastructureError(SmarterException):
    """Base class of the infrastructure app's exceptions."""


class InfrastructureConfigurationError(SmarterInfrastructureError):
    """
    An infrastructure service is misconfigured, or is refused in the unit tests.

    The real cloud and cluster credentials of the Smarter containers can create billable
    resources, so the real services refuse to run in the unit tests unless they are asked to.
    """


class InfrastructureNotReadyError(SmarterInfrastructureError):
    """An infrastructure service is not authenticated, or not connected."""


class InfrastructureResourceNotFoundError(SmarterInfrastructureError):
    """An infrastructure resource, e.g. a DNS zone or a certificate, does not exist."""


class InfrastructureTimeoutError(SmarterInfrastructureError):
    """An infrastructure resource did not reach the expected state in time."""


class DNSServiceError(SmarterInfrastructureError):
    """The DNS service failed."""


class DNSZoneNotFoundError(DNSServiceError, InfrastructureResourceNotFoundError):
    """A DNS zone does not exist."""


class DNSRecordTimeoutError(DNSServiceError, InfrastructureTimeoutError):
    """A DNS record did not appear in its zone in time."""


class CertificateServiceError(SmarterInfrastructureError):
    """The certificate service failed."""


class CertificateNotFoundError(CertificateServiceError, InfrastructureResourceNotFoundError):
    """A certificate does not exist."""


class CertificateNotIssuedError(CertificateServiceError):
    """A certificate exists, but is not issued."""


class CertificateTimeoutError(CertificateServiceError, InfrastructureTimeoutError):
    """A certificate was not issued, or its validation records were not generated, in time."""


class KubernetesServiceError(SmarterInfrastructureError):
    """The Kubernetes cluster is unavailable, or rejected a request."""


class EmailServiceError(SmarterInfrastructureError):
    """The email service is misconfigured."""


class SlackServiceError(SmarterInfrastructureError):
    """Slack could not be reached, or rejected a request."""


class LogServiceError(SmarterInfrastructureError):
    """The pod log store could not be reached, or rejected a query."""


class StorageServiceError(SmarterInfrastructureError):
    """The private object storage could not be reached, or rejected a request."""


class RemoteStorageServiceError(SmarterInfrastructureError):
    """An operator's own storage could not be reached, e.g. its role could not be assumed, or it rejected a request."""


__all__ = [
    "CertificateNotFoundError",
    "CertificateNotIssuedError",
    "CertificateServiceError",
    "CertificateTimeoutError",
    "DNSRecordTimeoutError",
    "DNSServiceError",
    "DNSZoneNotFoundError",
    "EmailServiceError",
    "InfrastructureConfigurationError",
    "InfrastructureNotReadyError",
    "InfrastructureResourceNotFoundError",
    "InfrastructureTimeoutError",
    "KubernetesServiceError",
    "LogServiceError",
    "RemoteStorageServiceError",
    "SlackServiceError",
    "SmarterInfrastructureError",
    "StorageServiceError",
]
