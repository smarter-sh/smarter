"""
The helper for AWS Certificate Manager (ACM), which issues TLS certificates for the domains of the AWS account.

:class:`AWSCertificateManager` offers the four requests that the platform makes: find, request, describe and delete a
certificate. :class:`~smarter.apps.core.infrastructure.providers.aws.certificates.ACMCertificateService` uses it to
implement the platform's certificate service.

The rest of the process, i.e. waiting for ACM to choose the validation records and creating them in DNS, is the same for
every cloud, and is in :class:`~smarter.apps.core.infrastructure.services.certificates.CertificateService`.

``tests/data/acm_certificate_detail.json`` in the infrastructure app is an example of ACM's description of a
certificate.
"""

from typing import Optional

from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

from .base import AWSBase
from .exceptions import AWSNotReadyError

logger = logging.getSmarterLogger(__name__)


class AWSCertificateManager(AWSBase):
    """
    The certificates of the platform's AWS account, as ACM stores them.

    A certificate that is requested here covers one domain. ACM issues it after it finds a DNS record that proves the
    control of the domain. ACM later renews a certificate that is in use, provided that the record still exists. ACM
    identifies a certificate by its ARN.

    :class:`~smarter.apps.core.infrastructure.providers.aws.certificates.ACMCertificateService` creates one instance
    when it is first used. The methods send one or more requests to ACM, and let the exceptions of boto3 through, except
    for a certificate that does not exist.
    """

    _client = None
    _client_type: str = "acm"

    @property
    def acm(self):
        """
        The boto3 client of ACM.

        :raises AWSNotReadyError: If AWS does not accept the credentials.
        """
        if not self.ready or not self.client:
            raise AWSNotReadyError(f"{self.formatted_class_name} is not ready to interact with AWS ACM.")
        return self.client

    def get_certificate_arn(self, domain_name: str) -> Optional[str]:
        """
        Return the ARN of a domain's certificate.

        ACM cannot search by domain, so the certificates of the account are listed until one matches.

        :param domain_name: The main domain of the certificate, which must match exactly.
        :returns: The ARN of the first match, or None if there is none.
        """
        for page in self.acm.get_paginator("list_certificates").paginate():
            for certificate in page["CertificateSummaryList"]:
                if certificate["DomainName"] == domain_name:
                    return certificate["CertificateArn"]
        return None

    def request_certificate(self, domain_name: str) -> str:
        """
        Request a certificate for one domain, to be validated with DNS.

        The certificate has no wildcard and no alternative names, so a single DNS record validates it.

        :param domain_name: The domain, e.g. ``example.com``.
        :returns: The ARN of the certificate, which is not issued yet.
        """
        response = self.acm.request_certificate(DomainName=domain_name, ValidationMethod="DNS")
        return response["CertificateArn"]

    def describe_certificate(self, certificate_arn: str) -> Optional[SmarterDictType]:
        """
        Return ACM's description of a certificate.

        :param certificate_arn: The ARN of the certificate.
        :returns: The ``Certificate`` of the response, or None if the certificate does not exist.
        """
        try:
            return self.acm.describe_certificate(CertificateArn=certificate_arn)["Certificate"]
        except self.acm.exceptions.ResourceNotFoundException:
            return None

    def delete_certificate(self, certificate_arn: str) -> None:
        """
        Delete a certificate.

        Deleting one that does not exist is not an error.

        :param certificate_arn: The ARN of the certificate.
        """
        try:
            self.acm.delete_certificate(CertificateArn=certificate_arn)
        except self.acm.exceptions.ResourceNotFoundException:
            pass


__all__ = ["AWSCertificateManager"]
