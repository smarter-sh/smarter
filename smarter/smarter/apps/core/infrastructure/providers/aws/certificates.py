"""
TLS certificates on AWS, with AWS Certificate Manager (ACM).

ACM issues certificates for the domains that an AWS customer controls. It proves the control with a DNS record: ACM
chooses a name and a value, and issues the certificate when it finds the record. The certificates that Smarter requests
are free of charge. They can be used only by other AWS services, such as a load balancer or CloudFront, because ACM does
not release their private keys.

:class:`ACMCertificateService` implements the primitives of
:class:`~smarter.apps.core.infrastructure.services.certificates.CertificateService`, which contains the operations and
an example of the complete process. The primitives call
:class:`~smarter.apps.core.infrastructure.providers.aws.helpers.acm.AWSCertificateManager`, and :func:`to_certificate`
converts AWS's description of a certificate to that of the platform. The id of a certificate is its ARN, e.g.
``arn:aws:acm:us-east-1:123456789012:certificate/1234abcd``.

The certificates of the hosts that Smarter deploys come from cert-manager in the Kubernetes cluster, not from ACM.
"""

from typing import TYPE_CHECKING, Optional

from smarter.lib.typing import SmarterDictType

from ...services.certificates import Certificate, CertificateService
from ...services.dns import DNSRecord, DNSService
from .helpers.acm import AWSCertificateManager

if TYPE_CHECKING:
    from .provider import AWSProvider


def to_certificate(description: SmarterDictType) -> Certificate:
    """
    Convert ACM's description of a certificate to a :class:`Certificate`.

    :param description: The ``Certificate`` of a ``DescribeCertificate`` response.
    :returns: The certificate. It has no validation records if ACM has not generated them yet.
    """
    records = [
        DNSRecord(
            name=option["ResourceRecord"]["Name"],
            type=option["ResourceRecord"]["Type"],
            values=[option["ResourceRecord"]["Value"]],
        )
        for option in description.get("DomainValidationOptions", [])
        if option.get("ResourceRecord")
    ]
    return Certificate(
        id=description["CertificateArn"],
        domain_name=description["DomainName"],
        status=description.get("Status", ""),
        validation_records=records,
    )


class ACMCertificateService(CertificateService):
    """
    The certificate authority of the platform's AWS account.

    A certificate is the proof, shown to every browser, that a server really belongs to the domain in its address. ACM
    issues such certificates, renews them, and gives them to the AWS services that need them.

    :class:`~smarter.apps.core.infrastructure.providers.aws.provider.AWSProvider` creates the service. The operations,
    such as :meth:`get_or_create_certificate`, are inherited. This class implements only the primitives that they call.

    :param provider: The AWS provider, whose credentials are used.
    :param dns: The DNS service in which the validation records are created, normally Route53.
    """

    def __init__(self, provider: "AWSProvider", dns: DNSService, **kwargs):
        super().__init__(provider.provider_name, dns, **kwargs)
        self.provider = provider
        self._acm: Optional[AWSCertificateManager] = None

    @property
    def ready(self) -> bool:
        """Whether AWS accepts the platform's credentials.

        Their permissions for ACM are not verified.
        """
        return self.provider.ready

    @property
    def acm(self) -> AWSCertificateManager:
        """
        The helper that calls the ACM API, created when it is first used.

        :raises InfrastructureConfigurationError: In the unit tests, unless the provider permits it.
        """
        if self._acm is None:
            self.provider.require_live()
            self._acm = AWSCertificateManager()
            self.connection_state(True)
        return self._acm

    def _find_certificate_id(self, domain_name: str) -> Optional[str]:
        """
        Return the ARN of the first certificate whose main domain is a given one.

        :param domain_name: The domain. A wildcard certificate that also covers it is not found.
        :returns: The ARN, or None if there is none.
        """
        return self.acm.get_certificate_arn(domain_name)

    def _request_certificate(self, domain_name: str) -> str:
        """
        Request a certificate that is validated with DNS.

        :param domain_name: The domain.
        :returns: The ARN of the certificate.
        """
        return self.acm.request_certificate(domain_name)

    def _describe_certificate(self, certificate_id: str) -> Optional[Certificate]:
        """
        Return a certificate.

        :param certificate_id: The ARN of the certificate.
        :returns: The certificate, or None if it does not exist.
        """
        description = self.acm.describe_certificate(certificate_id)
        return to_certificate(description) if description else None

    def _delete_certificate(self, certificate_id: str) -> None:
        """
        Delete a certificate.

        Deleting one that does not exist is not an error.

        :param certificate_id: The ARN of the certificate.
        """
        self.acm.delete_certificate(certificate_id)


__all__ = ["ACMCertificateService", "to_certificate"]
