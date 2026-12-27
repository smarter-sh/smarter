# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""
Configure the platform's access to AWS, and verify on startup that it works.

The platform uses AWS for DNS records, TLS certificates, S3 storage, the CDN and the Kubernetes cluster (EKS). boto3
finds the credentials itself, from the first of these sources that has them. In order of preference, they should come
from:

1. the IAM role of the pod's Kubernetes ServiceAccount (IRSA), in a deployed environment. AWS rotates these credentials
   automatically, and nothing stores them.
2. an AWS profile, in local development. See :attr:`AwsSettings.aws_profile`.
3. a static key pair, which is supported but logs a security warning, because it doesn't expire. See
   :data:`STATIC_AWS_KEY_PAIR_WARNING`.

:func:`aws_credentials_work` asks AWS whether it accepts the credentials. The result,
:attr:`AwsSettings.aws_is_configured`, determines, for example, whether media files are stored in S3 or on the local
disk. Without AWS, the platform runs but can't deploy LLMClients.

The module only determines the configuration. Code that calls AWS belongs in :mod:`smarter.apps.core.infrastructure`.
"""

import re
import time
from typing import Annotated, List, Optional, Union

import boto3
from botocore.exceptions import ConnectionError as BotocoreConnectionError
from botocore.exceptions import HTTPClientError, NoCredentialsError, ProfileNotFound
from pydantic import BaseModel, Field, PrivateAttr, SecretStr, ValidationInfo

from smarter.common.conf.const import DEFAULT_MISSING_VALUE, THE_EMPTY_SET
from smarter.common.conf.credentials import HeldBy
from smarter.common.conf.env import is_missing_value
from smarter.common.conf.util import (
    before_field_validator,
    comma_separated,
    field_default,
)
from smarter.common.const import SmarterPodCapabilities
from smarter.common.exceptions import SmarterConfigurationError, SmarterValueError
from smarter.common.helpers.processes import is_first_worker
from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)

STATIC_AWS_KEY_PAIR_WARNING = (
    "SECURITY WARNING: a static AWS key pair is configured (%s, from AWS_ACCESS_KEY_ID and "
    "AWS_SECRET_ACCESS_KEY). This is a security risk, and it is not recommended. A key pair never "
    "expires: it sits in every pod's environment and in the Helm release's Secret, and anyone who "
    "obtains it can use the AWS account from anywhere until it is revoked. Prefer IAM role-based "
    "credentials. On Kubernetes, that is IAM Roles for Service Accounts (IRSA), which the "
    "smarter-infrastructure Terraform modules create for each environment "
    "(aws/terraform/smarter/iam-irsa.tf: the smarter and smarter-backup roles, scoped to the "
    "platform's own permissions), and which the Helm chart assumes through serviceAccount.awsRoleArn "
    "and databaseScheduledBackup.awsRoleArn. Each pod then gets short-lived credentials that AWS "
    "rotates automatically, and that nothing stores. A key pair takes precedence over the role, so "
    "once the role is in place, remove AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY from the "
    "chart's env and from .env. For local development, prefer an AWS profile (AWS_PROFILE, e.g. "
    "with AWS IAM Identity Center) to a long-lived key pair."
)
"""The warning that is logged if a static AWS key pair is configured.

The argument is the name of the setting.
"""

AWS_REGIONS = [
    "us-east-1",
    "us-east-2",
    "us-west-1",
    "us-west-2",
    "af-south-1",
    "ap-east-1",
    "ap-east-2",
    "ap-northeast-1",
    "ap-northeast-2",
    "ap-northeast-3",
    "ap-south-1",
    "ap-south-2",
    "ap-southeast-1",
    "ap-southeast-2",
    "ap-southeast-3",
    "ap-southeast-4",
    "ap-southeast-5",
    "ap-southeast-6",
    "ap-southeast-7",
    "ca-central-1",
    "ca-west-1",
    "eu-central-1",
    "eu-central-2",
    "eu-north-1",
    "eu-south-1",
    "eu-south-2",
    "eu-west-1",
    "eu-west-2",
    "eu-west-3",
    "il-central-1",
    "me-central-1",
    "me-south-1",
    "mx-central-1",
    "sa-east-1",
]
"""
The commercial AWS regions, including those that an account must enable.

To use a region that isn't listed, such as a GovCloud region, set ``aws_regions``.
"""

_warned_static_aws_key_pair = False
"""Whether this process has already logged :data:`STATIC_AWS_KEY_PAIR_WARNING`."""


def warn_static_aws_key_pair(field_name: str) -> None:
    """
    Log a warning that a static AWS key pair is configured, once per process.

    :param field_name: The name of the setting, e.g. ``aws_access_key_id``.
    """
    global _warned_static_aws_key_pair  # pylint: disable=global-statement
    if _warned_static_aws_key_pair:
        return
    _warned_static_aws_key_pair = True
    logger.warning(STATIC_AWS_KEY_PAIR_WARNING, f"smarter_settings.{field_name}")


AWS_CREDENTIAL_METHODS = {
    "env": "a static key pair (AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY)",
    "explicit": "a static key pair passed to boto3",
    "shared-credentials-file": "the AWS profile {profile}, from ~/.aws/credentials",
    "config-file": "the AWS profile {profile}, from ~/.aws/config",
    "sso": "the AWS profile {profile}, by IAM Identity Center (SSO)",
    "assume-role": "the AWS profile {profile}, which assumes an IAM role",
    "custom-process": "the AWS profile {profile}, by its credential_process",
    "assume-role-with-web-identity": "the IAM role of the pod's ServiceAccount (IRSA)",
    "container-role": "the container's IAM role (EKS Pod Identity, or ECS)",
    "iam-role": "the EC2 instance's IAM role, from the instance metadata service",
}
"""Descriptions of the methods with which boto3 can obtain credentials, keyed by botocore's ``Credentials.method``."""


def aws_credentials_description(method: Optional[str], profile: Optional[str]) -> str:
    """
    Return a description of how boto3 authenticates.

    The description doesn't contain the credentials, the account id or the ARN of the role.

    :param method: botocore's ``Credentials.method``, e.g. ``shared-credentials-file``.
    :param profile: The name of the profile, e.g. ``default``.
    :returns: The description, e.g. ``the AWS profile default, from ~/.aws/credentials``.
    """
    template = AWS_CREDENTIAL_METHODS.get(str(method), f"boto3's {method} credentials")
    description = template.format(profile=profile)
    return description


AWS_UNREACHABLE_RETRY_DELAYS = (1, 2, 4, 8, 15, 15, 15)
"""
The delays, in seconds, between attempts to reach AWS, which add up to about a minute.

The egress proxy of a new node may not be ready yet when a pod starts, so a network error on startup is often temporary.
"""


AWS_NETWORK_ERRORS = (BotocoreConnectionError, HTTPClientError)
"""
The exceptions that indicate a network problem, and not that AWS rejected the credentials.

The ``ConnectionError`` of botocore includes proxy, endpoint and connection timeout errors, and ``HTTPClientError``
includes read timeouts.
"""


class SmarterAwsUnreachableError(SmarterConfigurationError):
    """
    Indicates that AWS can't be reached, so that it isn't known whether the credentials are valid.

    It differs from credentials that AWS rejects, because it is often temporary. A deployed pod exits when this
    exception is raised, and Kubernetes restarts it.
    """


def aws_session_with_credentials() -> Optional[tuple[boto3.Session, str]]:
    """
    Create a boto3 session, and log a warning if it has no credentials.

    :returns: The session, and the result of :func:`aws_credentials_description`. None if there are no credentials, or
        if the profile doesn't exist.
    """
    try:
        session = boto3.Session()
        credentials = session.get_credentials()
    except ProfileNotFound as e:
        logger.warning("AWS is not configured properly. The AWS profile %s was not found.", e.kwargs.get("profile"))
        return None
    if not credentials:
        logger.warning("AWS is not configured properly. No credentials were found.")
        return None
    method = aws_credentials_description(credentials.method, session.profile_name)
    return session, method


def ask_sts(session: boto3.Session, method: str) -> bool:
    """
    Verify the credentials of a session with AWS STS, and log a warning if they are rejected.

    :param session: The boto3 session.
    :param method: The result of :func:`aws_credentials_description`, for the log.
    :returns: True if AWS accepts the credentials.
    :raises botocore.exceptions.BotoCoreError: One of the :data:`AWS_NETWORK_ERRORS`, if AWS is unreachable.
    """
    try:
        sts = session.client("sts")
        sts.get_caller_identity()
    except AWS_NETWORK_ERRORS:
        raise
    except (NoCredentialsError, ProfileNotFound):
        logger.warning("AWS is not configured properly. AWS rejected the credentials of %s.", method)
        return False
    # pylint: disable=broad-except
    except Exception as e:
        logger.warning("Failed to connect to AWS with %s: %s", method, type(e).__name__)
        return False
    return True


def aws_credentials_work() -> bool:
    """
    Return whether AWS credentials are available and valid.

    The credentials are verified with ``sts.get_caller_identity()``, which requires no permission. If AWS is
    unreachable, the call is repeated after each of the :data:`AWS_UNREACHABLE_RETRY_DELAYS`. The log contains the
    method of authentication, but not the credentials, the account id or an ARN.

    :returns: True if AWS accepts the credentials, or False if they are missing or rejected.
    :raises SmarterAwsUnreachableError: If every attempt to reach AWS fails.
    """
    attempts = len(AWS_UNREACHABLE_RETRY_DELAYS) + 1
    last_error = ""
    for attempt in range(1, attempts + 1):
        # a new session each time: one whose credentials failed to refresh may keep the failure
        found = aws_session_with_credentials()
        if found is None:
            return False
        session, method = found
        try:
            accepted = ask_sts(session, method)
        except AWS_NETWORK_ERRORS as e:
            last_error = type(e).__name__
            if attempt == attempts:
                break
            delay = AWS_UNREACHABLE_RETRY_DELAYS[attempt - 1]
            logger.warning(
                "Could not reach AWS with %s (%s), attempt %s of %s. Trying again in %s seconds.",
                method,
                last_error,
                attempt,
                attempts,
                delay,
            )
            time.sleep(delay)
            continue
        if not accepted:
            return False
        log = logger.info
        if not is_first_worker("aws-credentials"):
            log = logger.debug
        log("AWS is configured: boto3 authenticates with %s, and AWS accepts it.", method)
        return True
    total = sum(AWS_UNREACHABLE_RETRY_DELAYS)
    raise SmarterAwsUnreachableError(
        f"Could not reach AWS in {attempts} attempts over {total} seconds ({last_error}). "
        "Check the egress proxy (HTTPS_PROXY) and the pod's network policies."
    )


class AwsSettings(BaseModel):
    """
    Declare the AWS credentials and region, the cloud provider, and the Kubernetes cluster.

    The credentials and the region have the names that the AWS tools use, without the prefix ``SMARTER_``, e.g.
    ``AWS_REGION``. An existing AWS configuration of a computer or a pod therefore applies to Smarter as well.
    """

    _aws_is_configured: Optional[bool] = PrivateAttr(default=None)
    """The cached value of :attr:`aws_is_configured`, or None if it hasn't been determined yet."""

    aws_profile: Optional[str] = Field(
        None,
        validation_alias="AWS_PROFILE",
        description="The AWS profile to use for authentication. If present, this will take precedence over AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY.",
        examples=["default", "smarter-profile"],
        title="AWS Profile",
    )
    """
    The AWS profile to authenticate with, from ``~/.aws/config`` or ``~/.aws/credentials``.

    It takes precedence over a static key pair.

    Environment variable: ``AWS_PROFILE``

    :type: Optional[str]
    :default: None
    """

    @before_field_validator("aws_profile")
    def validate_aws_profile(cls, v: Optional[str]) -> Optional[str]:
        """
        Replace an empty :attr:`aws_profile` with the default.

        :param v: The value.
        :returns: The profile. If the value is empty, it is the default, or None if there is no default.
        """
        if v in THE_EMPTY_SET:
            if field_default(cls, "aws_profile") == DEFAULT_MISSING_VALUE:
                return None
            return field_default(cls, "aws_profile")
        return v

    aws_access_key_id: Annotated[Optional[SecretStr], HeldBy(*SmarterPodCapabilities.aws)] = Field(
        None,
        validation_alias="AWS_ACCESS_KEY_ID",
        description="The AWS access key ID for authentication. Used if AWS_PROFILE is not set. Masked by pydantic SecretStr.",
        examples=["^AKIA[0-9A-Z]{16}$"],
        title="AWS Access Key ID",
    )
    """
    The access key id of a static AWS key pair.

    It is ignored if :attr:`aws_profile` is set.

    A static key pair isn't recommended. See :data:`STATIC_AWS_KEY_PAIR_WARNING`.

    Environment variable: ``AWS_ACCESS_KEY_ID``

    :type: Optional[SecretStr]
    :default: None
    :raises SmarterConfigurationError: If the value isn't a valid access key id.
    """

    @before_field_validator("aws_access_key_id")
    def validate_aws_access_key_id(cls, v: Optional[SecretStr], values: ValidationInfo) -> Optional[SecretStr]:
        """
        Verify the format of :attr:`aws_access_key_id`, and ignore it if a profile is set.

        :param v: The value.
        :param values: The validation context, which contains :attr:`aws_profile`.
        :returns: The value, or None if it is empty or :attr:`aws_profile` is set.
        :raises SmarterConfigurationError: If the format of the value is invalid.
        """
        if v is None:
            return None
        if isinstance(v, str):
            v = SecretStr(v)
        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError("could not convert aws_access_key_id value to SecretStr")

        if v.get_secret_value() in [None, "", DEFAULT_MISSING_VALUE]:
            return None
        aws_profile = values.data.get("aws_profile", None)
        if aws_profile and len(aws_profile) > 0 and aws_profile != DEFAULT_MISSING_VALUE:
            logger.warning("aws_access_key_id is being ignored. using aws_profile %s.", aws_profile)
            return None

        # validate the pattern of the access key id
        pattern = r"^AKIA[0-9A-Z]{16}$"
        if not re.match(pattern, v.get_secret_value()):
            raise SmarterConfigurationError("aws_access_key_id is not a valid AWS access key ID format.")

        warn_static_aws_key_pair("aws_access_key_id")
        return v

    aws_secret_access_key: Annotated[Optional[SecretStr], HeldBy(*SmarterPodCapabilities.aws)] = Field(
        None,
        validation_alias="AWS_SECRET_ACCESS_KEY",
        description="The AWS secret access key for authentication. Used if AWS_PROFILE is not set. Masked by pydantic SecretStr.",
        examples=["^[0-9a-zA-Z/+]{40}$"],
        title="AWS Secret Access Key",
    )
    """
    The secret access key of a static AWS key pair.

    It is ignored if :attr:`aws_profile` is set.

    A static key pair isn't recommended. See :data:`STATIC_AWS_KEY_PAIR_WARNING`.

    Environment variable: ``AWS_SECRET_ACCESS_KEY``

    :type: Optional[SecretStr]
    :default: None
    :raises SmarterConfigurationError: If the value isn't a valid secret access key.
    """

    @before_field_validator("aws_secret_access_key")
    def validate_aws_secret_access_key(cls, v: Optional[SecretStr], values: ValidationInfo) -> Optional[SecretStr]:
        """
        Verify the format of :attr:`aws_secret_access_key`, and ignore it if a profile is set.

        :param v: The value.
        :param values: The validation context, which contains :attr:`aws_profile`.
        :returns: The value, or None if it is empty or :attr:`aws_profile` is set.
        :raises SmarterConfigurationError: If the format of the value is invalid.
        """
        if v is None:
            return None
        if isinstance(v, str):
            v = SecretStr(v)
        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError("could not convert aws_secret_access_key value to SecretStr")

        if v.get_secret_value() in [None, "", DEFAULT_MISSING_VALUE]:
            return None
        aws_profile = values.data.get("aws_profile", None)
        if aws_profile and len(aws_profile) > 0 and aws_profile != DEFAULT_MISSING_VALUE:
            logger.warning("aws_secret_access_key is being ignored. using aws_profile %s.", aws_profile)
            return None

        # validate the pattern of the secret access key
        pattern = r"^[0-9a-zA-Z/+]{40}$"
        if not re.match(pattern, v.get_secret_value()):
            raise SmarterConfigurationError("aws_secret_access_key is not a valid AWS secret access key format.")

        warn_static_aws_key_pair("aws_secret_access_key")
        return v

    aws_regions: List[str] = Field(
        AWS_REGIONS,
        description="A list of AWS regions considered valid for this platform.",
        examples=["us-east-1", "us-west-2", "eu-west-1"],
        title="AWS Regions",
    )
    """
    The permitted values of :attr:`aws_region`, separated by commas.

    Environment variable: ``SMARTER_AWS_REGIONS``

    :type: List[str]
    :default: :data:`AWS_REGIONS`
    :raises SmarterConfigurationError: If the value isn't a list.
    """

    @before_field_validator("aws_regions")
    def validate_aws_regions(cls, v: Optional[Union[List[str], str]]) -> List[str]:
        """
        Split :attr:`aws_regions` into a list, or use all commercial regions if it is empty.

        :param v: A list, or a comma-separated string.
        :returns: The regions, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value isn't a list.
        """
        if v in THE_EMPTY_SET:
            return list(AWS_REGIONS)
        v = comma_separated(v)
        if not isinstance(v, list):
            raise SmarterConfigurationError(f"aws_regions of type {type(v)} is not a list.")
        return [str(region) for region in v]

    aws_region: Optional[str] = Field(
        None,
        validation_alias="AWS_REGION",
        description="The single AWS region in which all AWS service clients will operate.",
        examples=["us-east-1", "us-west-2", "eu-west-1"],
        title="AWS Region",
    )
    """
    The AWS region that contains the platform's resources, e.g. ``us-east-1``.

    It is required for all features that use AWS. It must be the region of the Kubernetes cluster.

    Environment variable: ``AWS_REGION``

    :type: Optional[str]
    :default: None
    :raises SmarterValueError: If the region isn't one of the :attr:`aws_regions`.
    """

    @before_field_validator("aws_region")
    def validate_aws_region(cls, v: Optional[str], values: ValidationInfo, **kwargs) -> Optional[str]:
        """
        Verify that :attr:`aws_region` is one of the :attr:`aws_regions`.

        :param v: The value.
        :param values: The validation context, which contains :attr:`aws_regions`.
        :returns: The region, or the default if the value is empty.
        :raises SmarterValueError: If the region isn't one of the :attr:`aws_regions`.
        """

        valid_regions = values.data.get("aws_regions", AWS_REGIONS)
        if v in THE_EMPTY_SET:
            if field_default(cls, "aws_region") == DEFAULT_MISSING_VALUE:
                return None
            return field_default(cls, "aws_region")
        if v not in valid_regions:
            raise SmarterValueError(f"aws_region {v} not in aws_regions: {valid_regions}")
        return v

    @property
    def aws_is_configured(self) -> bool:
        """
        Whether AWS credentials are available and valid.

        See :func:`aws_credentials_work`.

        boto3 obtains the credentials from the IAM role of the pod's ServiceAccount (IRSA), from a profile
        (:attr:`aws_profile`), or from a static key pair, which isn't recommended.

        The value is determined once, on startup, and cached. If AWS is unreachable, a deployed pod doesn't start,
        because it would otherwise run without S3 and the CDN until its next restart. See
        :meth:`aws_unreachable_is_fatal`. Elsewhere, the value is False.

        :type: bool
        :raises SmarterAwsUnreachableError: If AWS is unreachable and :meth:`aws_unreachable_is_fatal` returns True.
        """
        if self._aws_is_configured is None:
            logger.debug("Checking whether boto3 finds AWS credentials, and STS accepts them.")
            try:
                self._aws_is_configured = aws_credentials_work()
            except SmarterAwsUnreachableError as e:
                if self.aws_unreachable_is_fatal():
                    raise
                logger.warning("AWS is not configured: %s", e)
                self._aws_is_configured = False
        return self._aws_is_configured

    def aws_unreachable_is_fatal(self) -> bool:
        """
        Return whether the process must not start if AWS is unreachable.

        :class:`~smarter.common.conf.settings.Settings` overrides this method, because the answer depends on the
        environment and the kind of pod.

        :returns: False.
        """
        return False

    platform_cloud_provider: str = Field(
        "aws",
        description="The cloud provider of the platform's infrastructure services: DNS, TLS certificates, and the Kubernetes cluster's credentials.",
        examples=["aws", "memory"],
        title="Cloud Provider",
    )
    """
    The cloud provider of the infrastructure services: DNS, TLS certificates and the Kubernetes cluster.

    :mod:`smarter.apps.core.infrastructure.services` accesses the provider. The values are ``aws``, and ``memory`` for
    local development without a cloud account.

    Environment variable: ``SMARTER_PLATFORM_CLOUD_PROVIDER``

    :type: str
    :default: ``aws``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_cloud_provider")
    def validate_platform_cloud_provider(cls, v: Optional[str]) -> str:
        """
        Convert :attr:`platform_cloud_provider` to lower case.

        The name itself is not verified.

        :param v: The value.
        :returns: The provider in lower case, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_cloud_provider")
        if not isinstance(v, str):
            raise SmarterConfigurationError(f"cloud_provider of type {type(v)} is not a str.")
        return v.strip().lower()

    subsystem_k8s_cluster_name: Optional[str] = Field(
        None,
        description="The name of the Kubernetes cluster that hosts the platform, e.g. its EKS cluster on AWS.",
        examples=["apps-hosting-service"],
        title="Kubernetes Cluster Name",
    )
    """
    The name of the Kubernetes cluster to which LLMClients and LLMHosts are deployed.

    On AWS, this is an EKS cluster in the configured account. Without a cluster, the platform runs but can't deploy
    these resources.

    Environment variable: ``SMARTER_SUBSYSTEM_K8S_CLUSTER_NAME``

    :type: Optional[str]
    :default: None
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("subsystem_k8s_cluster_name")
    def validate_subsystem_k8s_cluster_name(cls, v: Optional[str]) -> Optional[str]:
        """
        Convert an empty value or a placeholder of :attr:`subsystem_k8s_cluster_name` to None.

        :param v: The value.
        :returns: The name, or None if the value is empty or a placeholder.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            v = field_default(cls, "subsystem_k8s_cluster_name")
        if is_missing_value(v):
            return None

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"k8s_cluster_name of type {type(v)} is not a str.")

        return v

    app_llmhost_node_role_arn: Optional[str] = Field(
        None,
        description="The IAM role of the node groups that Smarter creates for LLMHosts.",
        examples=["arn:aws:iam::123456789012:role/eks-node-role"],
        title="LLMHost Node Role ARN",
    )
    """
    The IAM role of the EKS node groups that Smarter creates for LLMHosts.

    If it isn't set, the role is that of the cluster's first managed node group that Smarter didn't create.

    Environment variable: ``SMARTER_APP_LLMHOST_NODE_ROLE_ARN``

    :type: Optional[str]
    :default: None
    """

    app_llmhost_node_subnet_ids: List[str] = Field(
        [],
        description="The subnets of the node groups that Smarter creates for LLMHosts.",
        examples=[["subnet-0123456789abcdef0"]],
        title="LLMHost Node Subnet IDs",
    )
    """
    The subnets of the EKS node groups that Smarter creates for LLMHosts, separated by commas.

    The ``subnet_ids`` of an LLMHostCompute take precedence. If neither is set, the subnets are those of the cluster's
    first managed node group that Smarter didn't create.

    A single subnet is recommended. The volume of a model exists in only one availability zone, so an LLMHost that
    retains its volume can't be relaunched in another zone.

    Environment variable: ``SMARTER_APP_LLMHOST_NODE_SUBNET_IDS``

    :type: List[str]
    :default: An empty list
    :raises SmarterConfigurationError: If the value isn't a list.
    """

    @before_field_validator("app_llmhost_node_subnet_ids")
    def validate_app_llmhost_node_subnet_ids(cls, v: Optional[Union[List[str], str]]) -> List[str]:
        """
        Split :attr:`app_llmhost_node_subnet_ids` into a list.

        :param v: A list, or a comma-separated string.
        :returns: The subnets.
        :raises SmarterConfigurationError: If the value isn't a list.
        """
        if v in THE_EMPTY_SET:
            return []
        v = comma_separated(v)
        if not isinstance(v, list):
            raise SmarterConfigurationError(f"llmhost_node_subnet_ids of type {type(v)} is not a list.")
        return [str(subnet) for subnet in v]


__all__ = ["AwsSettings", "SmarterAwsUnreachableError"]
