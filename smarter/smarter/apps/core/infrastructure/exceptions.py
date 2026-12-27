"""
The exceptions of the infrastructure app, which are the only ones that a caller of the services needs to handle.

Each cloud SDK has exceptions of its own. If they reached the platform, the platform would depend on the SDK. The base
class of the services therefore translates them:
:meth:`~smarter.apps.core.infrastructure.services.base.InfrastructureService.operation` raises an SDK's error again as
the exception of the service that failed, such as :class:`DNSServiceError`, with the original error as its cause.

**Choosing what to catch**

- :class:`SmarterInfrastructureError` covers every failure of the infrastructure.
- The exception of a service, such as :class:`StorageServiceError`, covers the failures of that service's backend.
- :class:`InfrastructureNotReadyError` is separate from the services' own exceptions. A caller that handles both an
  unconfigured and a failing service must catch both, e.g. ``except (StorageServiceError,
  InfrastructureNotReadyError)``.
- :class:`InfrastructureResourceNotFoundError` and :class:`InfrastructureTimeoutError` classify a failure by its cause.
  An exception such as :class:`DNSZoneNotFoundError` inherits from both its service's exception and one of these.
"""

from smarter.common.exceptions import SmarterException


class SmarterInfrastructureError(SmarterException):
    """
    The base class of the infrastructure app's exceptions.

    Catch it to handle every failure of the infrastructure in the same way. For example, the ``smarter status`` endpoint
    reports the error in place of the cluster's description, so that the rest of the status is still returned.
    """


class InfrastructureConfigurationError(SmarterInfrastructureError):
    """
    Raised when an infrastructure service is misconfigured, or would reach real infrastructure from the unit tests.

    - ``get_provider()`` raises it if ``smarter_settings.platform_cloud_provider`` names a provider that is not
      registered.
    - ``refuse_in_unit_tests()`` raises it in the unit tests. The cloud and cluster credentials of the Smarter
      containers are real, and can create billable resources, so a real service runs in a test only if the test passes
      ``allow_in_tests=True``.
    """


class InfrastructureNotReadyError(SmarterInfrastructureError):
    """
    Raised when an infrastructure service is used before it is authenticated, or where it is not configured.

    ``InfrastructureService.require_ready()`` raises it before a request is sent, so nothing was changed. For example,
    the MCPServer's log tools catch it and report that they are not available on a platform that has no log store.
    """


class InfrastructureResourceNotFoundError(SmarterInfrastructureError):
    """
    The base class of the exceptions that report a missing resource, such as a DNS zone or a certificate.

    It is raised only through its subclasses, :class:`DNSZoneNotFoundError` and :class:`CertificateNotFoundError`. Catch
    it to handle a missing resource of any service.
    """


class InfrastructureTimeoutError(SmarterInfrastructureError):
    """
    The base class of the exceptions that report a resource that did not reach the expected state in time.

    It is raised only through its subclasses, :class:`DNSRecordTimeoutError` and :class:`CertificateTimeoutError`. The
    resource itself may exist, and can still reach the expected state later, so the caller can check again.
    """


class DNSServiceError(SmarterInfrastructureError):
    """
    Raised when a DNS operation fails, e.g. because the provider rejects a change to a record.

    ``DNSService`` raises it in place of the cloud SDK's exception, which is its cause.
    """


class DNSZoneNotFoundError(DNSServiceError, InfrastructureResourceNotFoundError):
    """
    Raised when an operation needs a DNS zone or an address record that does not exist.

    ``DNSService.get_name_servers()`` raises it for an unknown zone id. ``DNSService.create_domain_a_record()`` also
    raises it if the parent domain has no A record to copy. ``DNSService.get_zone()`` returns None instead.
    """


class DNSRecordTimeoutError(DNSServiceError, InfrastructureTimeoutError):
    """
    Raised when a DNS record that was written does not appear in its zone within the permitted number of attempts.

    The record was already submitted to the provider. A Celery task that catches the exception can therefore schedule
    itself again, and the next call to ``DNSService.get_or_create_record()`` finds the record.
    """


class CertificateServiceError(SmarterInfrastructureError):
    """
    Raised when a certificate operation fails, e.g. because the provider rejects a request for a certificate.

    ``CertificateService`` raises it in place of the cloud SDK's exception, which is its cause.
    """


class CertificateNotFoundError(CertificateServiceError, InfrastructureResourceNotFoundError):
    """
    Raised when the provider has no certificate with the given id.

    ``CertificateService.get_certificate()`` raises it. A certificate can take a few seconds to exist after it is
    requested, so ``CertificateService.wait_for_validation_records()`` ignores the exception until its last attempt.
    """


class CertificateNotIssuedError(CertificateServiceError):
    """
    Represents a certificate that exists, but has not been issued.

    It is reserved for code that requires an issued certificate. The infrastructure services do not raise it:
    ``CertificateService.is_issued()`` returns False instead.
    """


class CertificateTimeoutError(CertificateServiceError, InfrastructureTimeoutError):
    """
    Raised when the provider does not generate a certificate's validation records in the permitted number of attempts.

    ``CertificateService.wait_for_validation_records()`` raises it. The request for the certificate remains valid, so
    the caller can check again later.
    """


class KubernetesServiceError(SmarterInfrastructureError):
    """
    Raised when the Kubernetes cluster rejects a manifest, or when a deletion does not specify what to delete.

    ``KubernetesService.apply_manifest()`` raises it with kubectl's error output. The methods that read or delete
    resources usually report a failure in their return value instead, such as None or False.
    """


class EmailServiceError(SmarterInfrastructureError):
    """
    Raised when an email cannot be delivered, because the service is misconfigured or its provider refuses the message.

    The exception does not reach the caller of ``EmailService.send_email()``, which catches it, sends the
    ``email_failed`` signal and returns False, so that a failed email never breaks the request that sends it.
    """


class SlackServiceError(SmarterInfrastructureError):
    """
    Raised when Slack cannot be reached or rejects a request, e.g. because the bot lacks a scope.

    Only the methods of ``SlackService`` that read from Slack, such as ``channel_history()``, let it reach their caller.
    ``post_message()`` and ``upload_file()`` log it, and return None or False.
    """


class LogServiceError(SmarterInfrastructureError):
    """
    Raised when the log store, Loki, cannot be reached, rejects a query, or returns an unexpected response.

    The message contains the HTTP status and Loki's explanation, e.g. of an invalid regular expression. The MCPServer's
    log tools return it to the staff member who ran the query.
    """


class StorageServiceError(SmarterInfrastructureError):
    """
    Raised when the platform's private object storage fails, or a presigned URL is requested for an invalid duration.

    ``StorageService`` raises it in place of the cloud SDK's exception, which is its cause. Reading an object that does
    not exist also raises it.
    """


class RemoteStorageServiceError(SmarterInfrastructureError):
    """
    Raised when Smarter cannot read an operator's own storage, or a download URL is requested for an invalid duration.

    The usual cause is the operator's configuration: the role does not trust the platform, the external id does not
    match, or the role does not permit listing the bucket. The message contains the provider's explanation.
    """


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
