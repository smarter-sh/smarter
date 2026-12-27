"""
The exceptions of the AWS helpers.

The helpers raise them for problems that Smarter itself detects, such as missing credentials. An error that AWS reports,
e.g. a missing permission, is raised by boto3 with an exception of its own. The infrastructure services translate both
before they reach the platform, so only the AWS provider needs these classes.
"""

from smarter.apps.core.infrastructure.exceptions import (
    InfrastructureNotReadyError,
    SmarterInfrastructureError,
)


class SmarterAWSError(SmarterInfrastructureError):
    """
    Raised when an AWS helper cannot do its work for a reason that Smarter detects itself.

    Examples are a helper without a client type, and a token for the EKS cluster that could not be signed. It is also
    the base class of :class:`AWSNotReadyError`.
    """


class AWSNotReadyError(SmarterAWSError, InfrastructureNotReadyError):
    """
    Raised when an AWS helper is used without valid credentials, or without the name of the EKS cluster.

    Nothing was sent to the service in question. It is also an ``InfrastructureNotReadyError``, so code that handles
    that exception does not have to know that the cloud is AWS.
    """


__all__ = ["AWSNotReadyError", "SmarterAWSError"]
