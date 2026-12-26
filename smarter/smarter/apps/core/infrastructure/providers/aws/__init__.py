"""
Amazon Web Services (AWS) as the platform's cloud provider: the default, and the only real cloud that is implemented.

The package translates what Smarter needs into the products of AWS: DNS records in Route53, certificates in Certificate
Manager, private files in S3, a Kubernetes cluster in EKS and, if the operator selects it, email with Simple Email
Service.

- :mod:`~.provider`: :class:`AWSProvider`, which represents the AWS account and creates the services.
- :mod:`~.dns`, :mod:`~.certificates`, :mod:`~.storage` and :mod:`~.remote_storage`: the services, each of which
  implements the primitives of a service in :mod:`smarter.apps.core.infrastructure.services`.
- :mod:`~.email`: the delivery of email with Simple Email Service. Email does not depend on the cloud provider's class,
  and is selected separately, with ``SMARTER_SUBSYSTEM_EMAIL_BACKEND=ses``.
- :mod:`~.helpers`: the code that calls the AWS SDK for DNS, certificates and EKS, and authenticates.

The platform does not import the package. It uses :mod:`smarter.apps.core.infrastructure.services`, which selects this
provider when ``smarter_settings.platform_cloud_provider`` is ``aws``. The exception is code that manages something that
exists only on AWS, such as the EKS node groups of self-hosted LLMs
(:class:`~smarter.apps.backoffice.llmhost.services.nodegroups.EKSNodeGroupBackend`).
"""

from .provider import AWSProvider

__all__ = ["AWSProvider"]
