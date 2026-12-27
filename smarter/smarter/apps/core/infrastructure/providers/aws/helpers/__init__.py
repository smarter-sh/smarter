"""
The code that talks to AWS: small classes around boto3, Amazon's SDK for Python.

They exist so that the AWS services of the parent package can work with operations such as "find the hosted zone of a
domain", instead of with the pages, retries and response formats of the AWS API.

- :class:`~.base.AWSBase`: finds the platform's AWS credentials, and authenticates. The other classes inherit from it.
- :class:`~.route53.AWSRoute53`: hosted zones and DNS records.
- :class:`~.acm.AWSCertificateManager`: TLS certificates.
- :class:`~.eks.AWSEks`: the Kubernetes cluster, its health and its credentials.
- :mod:`~.exceptions`: the exceptions that they raise.

Only :class:`~smarter.apps.core.infrastructure.providers.aws.AWSProvider` and its services use the helpers. The helpers
send no signals and write nothing to the ledger, so a resource that was created with one directly would not be recorded.
The rest of the platform uses :mod:`smarter.apps.core.infrastructure.services`. S3 and Simple Email Service have no
helper, because their services call boto3 themselves.
"""
