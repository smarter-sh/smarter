"""
The connection to AWS: how Smarter finds its credentials, and verifies as whom AWS knows it.

Smarter runs in several places, and AWS credentials take another form in each: the IAM role of a pod on Kubernetes, a
named profile on a developer's computer, or an access key pair. :class:`AWSBase` finds whichever is configured, and
creates a boto3 session from it. The helpers for the individual AWS services inherit from it.

**How the credentials are found**

The first that applies is used:

1. **AWS Lambda.** ``AWS_DEPLOYED`` is set, and boto3 obtains the credentials from the environment.
2. **A profile**: ``smarter_settings.aws_profile``, which names a section of the developer's AWS configuration files.
3. **An access key pair**: the constructor's arguments, or else ``smarter_settings.aws_access_key_id`` and
   ``smarter_settings.aws_secret_access_key``, together with a region. They do not expire, and are not recommended.
4. **The IAM role of the pod** (IAM Roles for Service Accounts, IRSA). Kubernetes sets ``AWS_ROLE_ARN`` and
   ``AWS_WEB_IDENTITY_TOKEN_FILE``, and boto3 exchanges the token in the file for temporary credentials.

If none applies, an error is logged, and the helper is never ready. AWS has not accepted the credentials until
:attr:`AWSBase.identity` is read, which asks AWS as whom they are known.

The rest of the platform does not use this module, but :mod:`smarter.apps.core.infrastructure.services`.
"""

# python stuff
import os
from functools import cached_property
from typing import Optional

import boto3  # AWS SDK for Python https://boto3.amazonaws.com/v1/documentation/api/latest/index.html
import botocore.exceptions
from pydantic import SecretStr

from smarter.common.conf import smarter_settings

# our stuff
from smarter.common.helpers.console_helpers import SmarterFormattedText
from smarter.common.mixins import SmarterHelperMixin
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

from .exceptions import SmarterAWSError

logger = logging.getSmarterLogger(__name__)


def access_key_value(argument: Optional[str], setting: Optional[SecretStr]) -> tuple[Optional[str], Optional[str]]:
    """
    Return one half of an access key pair, i.e. its id or its secret, and where it came from.

    :param argument: The value that was passed to the constructor, which takes precedence.
    :param setting: The value of the corresponding setting.
    :returns: The value and its source, ``passed parameter`` or ``smarter_settings``. Both are None if there is no
        value.
    """
    if argument:
        return argument, "passed parameter"
    if setting:
        return setting.get_secret_value(), "smarter_settings"
    return None, None


# pylint: disable=too-many-instance-attributes,too-many-public-methods
class AWSBase(SmarterHelperMixin):
    """
    A connection to the platform's AWS account, with one set of credentials.

    It corresponds to being signed in to AWS. AWS knows the caller as a user or a role of an account, and that identity
    determines what the caller may do. This class finds the credentials, signs in when that is first necessary, and
    reports the identity. It performs no work in AWS itself.

    :class:`~smarter.apps.core.infrastructure.providers.aws.provider.AWSProvider` creates one instance to authenticate.
    The helpers :class:`~.route53.AWSRoute53`, :class:`~.acm.AWSCertificateManager` and :class:`~.eks.AWSEks` inherit
    from it, and each authenticates separately. A subclass sets ``_client_type`` to the name of an AWS service, e.g.
    ``route53``, and :attr:`client` then returns the boto3 client of that service.

    The instance passes through three states:

    1. :attr:`authentication_credentials_are_initialized`: the constructor found credentials. The module's documentation
       describes where it looks. Nothing has been sent to AWS.
    2. :attr:`aws_session`: a boto3 session exists. Still nothing has been sent.
    3. :attr:`ready`: AWS confirmed the :attr:`identity`. The answer is kept, so credentials that are revoked later are
       not noticed here.

    Every argument of the constructor is optional, and replaces the corresponding setting.

    :param aws_access_key_id: The id of an access key. A profile takes precedence over an access key pair.
    :param aws_secret_access_key: The secret of the access key.
    :param aws_region: The AWS region, e.g. ``us-east-1``.
    :param aws_profile: The name of an AWS profile.
    :param shared_resource_identifier: The prefix of the names of shared cloud resources.
    :param environment: The name of the environment, e.g. ``alpha``.
    :param environment_domain: The domain of the environment.
    :param root_domain: The root domain of the platform.
    :param debug_mode: Whether debug mode is enabled. It is also enabled if the setting is.
    :param init_info: A text to log, at the level DEBUG, when the instance is created.
    """

    _aws_access_key_id: Optional[str] = None
    _aws_secret_access_key: Optional[str] = None
    _aws_region: Optional[str] = None
    _aws_profile: Optional[str] = None

    _aws_access_key_id_source: Optional[str] = None
    _aws_secret_access_key_source: Optional[str] = None

    _authentication_credentials_are_initialized: bool = False
    _domain = None
    _aws_session = None
    _client = None
    _client_type: Optional[str] = None

    _root_domain: str = smarter_settings.platform_root_domain
    _environment: str = smarter_settings.environment
    _environment_domain: Optional[str] = None
    _shared_resource_identifier: Optional[str] = None
    _debug_mode: bool = False

    _connected: bool = False
    _identity: Optional[SmarterDictType] = None

    # pylint: disable=too-many-arguments
    def __init__(
        self,
        aws_access_key_id: Optional[str] = None,
        aws_secret_access_key: Optional[str] = None,
        aws_region: Optional[str] = None,
        aws_profile: Optional[str] = None,
        shared_resource_identifier: Optional[str] = None,
        environment: Optional[str] = None,
        environment_domain: Optional[str] = None,
        root_domain: Optional[str] = None,
        debug_mode: bool = False,
        init_info: Optional[str] = None,
    ):
        super().__init__()
        logger.debug("initializing")

        self._shared_resource_identifier = (
            shared_resource_identifier or smarter_settings.platform_shared_resource_identifier
        )
        self._environment = environment or smarter_settings.environment

        self._root_domain = root_domain or smarter_settings.platform_root_domain
        self._environment_domain = environment_domain or smarter_settings.environment_platform_domain
        self._debug_mode = debug_mode or smarter_settings.debug_mode

        if init_info:
            logger.debug(init_info)

        # ----------------------------------------------------------------------
        # AWS authentication. Hereon we only want to initialize whatever is
        # needed to establish a connection to AWS.
        # ----------------------------------------------------------------------

        # priority 1: AWS IAM role based security
        if not self.authentication_credentials_are_initialized and self.is_aws_deployed:
            # If we're running inside AWS Lambda, then we don't need to set the AWS credentials.
            logger.debug("running inside AWS Lambda")
            self._aws_access_key_id_source = "overridden by IAM role-based security"
            self._aws_secret_access_key_source = "overridden by IAM role-based security"
            self._authentication_credentials_are_initialized = True

        # initialize credentials from smarter_settings unless any of these were passed as parameters
        self._aws_access_key_id, key_id_source = access_key_value(aws_access_key_id, smarter_settings.aws_access_key_id)
        self._aws_secret_access_key, secret_source = access_key_value(
            aws_secret_access_key, smarter_settings.aws_secret_access_key
        )
        self._aws_region = aws_region or smarter_settings.aws_region
        self._aws_profile = aws_profile or smarter_settings.aws_profile

        # priority 2: aws_profile
        if not self.authentication_credentials_are_initialized:
            if self.aws_profile:
                self._aws_access_key_id_source = "aws_profile"
                self._aws_secret_access_key_source = "aws_profile"
                self._authentication_credentials_are_initialized = True

        # priority 3: aws_access_key_id and aws_secret_access_key
        if (
            not self.authentication_credentials_are_initialized
            and self.aws_access_key_id
            and self.aws_secret_access_key
            and self.aws_region
        ):
            self._authentication_credentials_are_initialized = True
            self._aws_access_key_id_source = key_id_source
            self._aws_secret_access_key_source = secret_source

        # priority 4: the pod's IAM role (IRSA). Static credentials win, as they do in boto3's
        # default credential chain, so a pod that has both is labeled with the one it uses.
        if not self.authentication_credentials_are_initialized and self.is_aws_web_identity_configured:
            logger.debug("using the pod's IAM role (IRSA)")
            self._aws_access_key_id_source = "IAM role for service accounts"
            self._aws_secret_access_key_source = "IAM role for service accounts"
            self._authentication_credentials_are_initialized = True

        msg = f"AWS credentials are {self.authentication_credentials_state}"
        if self.authentication_credentials_are_initialized:
            logger.debug(msg)
        else:
            logger.error(msg)

    @property
    def formatted_class_name(self) -> str:
        """The name of the class with its module, formatted for the log and for error messages."""
        return f"{SmarterFormattedText.text(__name__)}.{self.__class__.__name__}"

    @property
    def client(self):
        """
        The boto3 client of the helper's AWS service, created when it is first used, or None if AWS is not ready.

        :raises SmarterAWSError: If the class does not define a client type.
        """
        if self._client:
            return self._client

        if not self.client_type:
            raise SmarterAWSError("Client type is not specified.")

        if not self.ready:
            logger.error("AWS session is not ready")
            return None
        try:
            logger.debug("creating AWS %s client", self.client_type.upper())
            if not isinstance(self.aws_session, boto3.Session):
                logger.error("AWS session is not available. Cannot create client.")
                return None
            self._client = self.aws_session.client(self.client_type)
            msg = f"{SmarterFormattedText.text(f'AWS Boto {type(self._client).__name__} client created', SmarterFormattedText.BRIGHT_GREEN)}."
            logger.debug(msg)
        except botocore.exceptions.BotoCoreError as e:
            logger.error(
                "Failed to create AWS %s client: %s",
                self.client_type.upper(),
                str(e),
            )
            return None
        return self._client

    @property
    def client_type(self) -> Optional[str]:
        """
        The name of the AWS service that the helper calls, as boto3 spells it, e.g. ``route53``.

        It is None in the base class.
        """
        return self._client_type

    @property
    def identity(self) -> Optional[SmarterDictType]:
        """
        The user or role as which AWS knows the platform, or None if AWS does not accept the credentials.

        The first use asks AWS's Security Token Service (STS), and a successful answer is kept. A failure is logged, and
        the next use asks again.

        For example:

        .. code-block:: json

            {
                "UserId": "AIDACKCEVSQ6C2EXAMPLE",
                "Account": "123456789012",
                "Arn": "arn:aws:iam::123456789012:user/Alice",
                "ResponseMetadata": {"HTTPStatusCode": 200, "RetryAttempts": 0}
            }

        ``Account`` is the number of the AWS account, and ``Arn`` identifies the user or role in it.
        ``ResponseMetadata`` describes only the response, and is abbreviated here.
        """
        if self._identity:
            return self._identity
        if not self.authentication_credentials_are_initialized:
            logger.warning("requested but AWSBase is not initialized")
            return None

        try:
            logger.debug("fetching AWS IAM identity")
            self._identity = self.aws_session.client("sts").get_caller_identity() if self.aws_session else None
        # pylint: disable=broad-exception-caught
        except Exception as e:
            msg = f"{SmarterFormattedText.text('could not fetch AWS IAM identity due to an error', SmarterFormattedText.DARK_RED)}: {e}"
            logger.error(msg)
            self._identity = None

        if self._identity:
            # the identity has the id of the AWS account, so it is not logged. handle_infrastructure_authenticated()
            # logs the last four digits of the id, which are enough to distinguish accounts.
            msg = SmarterFormattedText.text("successfully fetched AWS IAM identity.", SmarterFormattedText.BRIGHT_GREEN)
            logger.debug(msg)
        else:
            msg = f"{SmarterFormattedText.text('could not fetch AWS IAM identity.', SmarterFormattedText.DARK_RED)}"
            logger.error(msg)
        return self._identity

    @cached_property
    def version(self) -> str:
        """The version of boto3, the AWS SDK for Python."""
        return boto3.__version__

    @property
    def debug_mode(self) -> bool:
        """Whether debug mode is enabled, by the constructor or by ``smarter_settings.debug_mode``."""
        return self._debug_mode

    @property
    def authentication_credentials_are_initialized(self) -> bool:
        """
        Whether the constructor found credentials.

        It does not mean that AWS accepts them, which only :attr:`ready` shows.
        """
        return self._authentication_credentials_are_initialized

    @property
    def is_aws_deployed(self) -> bool:
        """
        Whether the process runs in AWS Lambda, which the environment variable ``AWS_DEPLOYED`` indicates.

        Any value that is not empty counts, including ``False``.
        """
        return bool(os.environ.get("AWS_DEPLOYED", False))

    @property
    def is_aws_web_identity_configured(self) -> bool:
        """
        Whether the pod has an IAM role of its own, with IAM Roles for Service Accounts (IRSA).

        EKS sets ``AWS_ROLE_ARN`` and ``AWS_WEB_IDENTITY_TOKEN_FILE`` in the pods of a ServiceAccount that is annotated
        with a role. boto3 then assumes the role. The value is True if both are set.
        """
        role_arn = os.environ.get("AWS_ROLE_ARN")
        token_file = os.environ.get("AWS_WEB_IDENTITY_TOKEN_FILE")
        return bool(role_arn) and bool(token_file)

    @property
    def aws_is_configured(self) -> bool:
        """
        Whether ``smarter_settings`` found AWS credentials that AWS accepted when the settings were created.

        The setting is independent of the credentials of this instance.
        """
        return smarter_settings.aws_is_configured

    @property
    def aws_profile(self) -> Optional[str]:
        """The name of the AWS profile, or None if no profile is used."""
        return self._aws_profile

    @property
    def aws_account_id(self) -> Optional[str]:
        """
        The number of the platform's AWS account, or None if AWS does not accept the credentials.

        For example, ``123456789012``.
        """
        if not self.ready:
            return None

        if not isinstance(self.identity, dict):
            return None

        return self.identity.get("Account", None)

    @property
    def aws_iam_arn(self) -> Optional[str]:
        """
        The ARN of the user or role as which AWS knows the platform, or None if AWS does not accept the credentials.

        For example, ``arn:aws:iam::123456789012:user/Alice``.
        """
        if not self.ready:
            return None

        if not isinstance(self.identity, dict):
            return None

        return self.identity.get("Arn", None)

    @property
    def aws_region(self) -> Optional[str]:
        """The AWS region to which requests are sent, e.g. ``us-east-1``."""
        return self._aws_region

    @property
    def aws_access_key_id_source(self) -> Optional[str]:
        """
        Where the credentials came from, for the log and for diagnosis, or None if none were found.

        The values are ``overridden by IAM role-based security`` (AWS Lambda), ``aws_profile``, ``passed parameter`` (an
        access key that was passed to the constructor), ``smarter_settings`` (an access key from the settings) and
        ``IAM role for service accounts``.
        """
        return self._aws_access_key_id_source

    @property
    def aws_access_key_id(self) -> Optional[str]:
        """The id of the access key, or None if there is none.

        It is not necessarily the credential in use.
        """
        return self._aws_access_key_id

    @property
    def aws_secret_access_key_source(self) -> Optional[str]:
        """Where the credentials came from.

        It has the same values as :attr:`aws_access_key_id_source`.
        """
        return self._aws_secret_access_key_source

    @property
    def aws_secret_access_key(self) -> Optional[str]:
        """The secret of the access key, in plain text, or None if there is none.

        It must never be logged.
        """
        return self._aws_secret_access_key

    @property
    def aws_auth(self) -> dict[str, Optional[str]]:
        """
        A summary of the authentication that contains no secret.

        It contains the profile, the region, and where the credentials came from.
        """
        retval = {
            "aws_profile": self.aws_profile,
            "aws_access_key_id_source": self.aws_access_key_id_source,
            "aws_secret_access_key_source": self.aws_secret_access_key_source,
            "aws_region": self.aws_region,
        }
        return retval

    @property
    def aws_session(self) -> Optional[boto3.Session]:
        """
        The boto3 session, created when it is first used, or None if it cannot be created.

        The profile is tried first, then the access key pair, and then boto3's own search, which finds the IAM role of a
        pod. Creating a session sends nothing to AWS.
        """
        if self._aws_session:
            return self._aws_session

        logger.debug("establishing AWS boto session")
        if not self.authentication_credentials_are_initialized:
            msg = f"{SmarterFormattedText.text('AWSBase is not initialized', SmarterFormattedText.DARK_RED)}"
            logger.error(msg)
            return None

        if self.aws_profile:
            session = self._aws_session_from_profile()
            if session:
                return session

        if self.aws_access_key_id is not None and self.aws_secret_access_key is not None:
            session = self._aws_session_from_key_pair()
            if session:
                return session

        return self._aws_session_from_default_chain()

    def _aws_session_from_profile(self) -> Optional[boto3.Session]:
        """
        Create the boto3 session with the AWS profile, and keep it.

        :returns: The session, or None if the profile does not exist, which is logged.
        """
        try:
            self._aws_session = boto3.Session(profile_name=self.aws_profile, region_name=self.aws_region)
        except botocore.exceptions.ProfileNotFound:
            msg = f"{SmarterFormattedText.text(f'Unable to establish AWS boto session: aws_profile {self.aws_profile} not found', SmarterFormattedText.DARK_RED)}"
            logger.error(msg)

        if self._aws_session:
            msg = f"{SmarterFormattedText.text('established AWS boto session using aws_profile', SmarterFormattedText.BRIGHT_GREEN)}: {self.aws_profile}"
            logger.debug(msg)
            return self._aws_session
        msg = f"{SmarterFormattedText.text('Unable to establish AWS boto session using aws_profile', SmarterFormattedText.DARK_RED)}: {self.aws_profile}"
        logger.error(msg)
        return None

    def _aws_session_from_key_pair(self) -> Optional[boto3.Session]:
        """
        Create the boto3 session with the access key pair, and keep it.

        :returns: The session, or None if it cannot be created, which is logged.
        """
        try:
            self._aws_session = boto3.Session(
                region_name=self.aws_region,
                aws_access_key_id=self.aws_access_key_id,
                aws_secret_access_key=self.aws_secret_access_key,
            )
        except Exception as e:  # pylint: disable=broad-exception-caught
            msg = f"{SmarterFormattedText.text('Encountered an error while attempting to establish AWS boto session using aws key-pair', SmarterFormattedText.DARK_RED)}: {e}"
            logger.error(msg)

        if self._aws_session:
            msg = f"{SmarterFormattedText.text('established AWS boto session using aws key-pair', SmarterFormattedText.BRIGHT_GREEN)}"
            logger.debug(msg)
            return self._aws_session
        msg = f"{SmarterFormattedText.text('Unable to establish AWS boto session using aws key-pair', SmarterFormattedText.DARK_RED)}"
        logger.error(msg)
        return None

    def _aws_session_from_default_chain(self) -> Optional[boto3.Session]:
        """
        Create the boto3 session with the credentials that boto3 finds itself, such as an IAM role, and keep it.

        A session is created even if boto3 finds none. The first request to AWS then fails.

        :returns: The session, or None if it cannot be created, which is logged.
        """
        if self.is_aws_deployed or self.is_aws_web_identity_configured:
            # boto3's default credential chain finds the IAM role.
            logger.debug("creating aws_session with the IAM role")
        else:
            logger.warning("creating new aws_session without aws credentials")

        try:
            self._aws_session = boto3.Session(region_name=self.aws_region)
        except Exception as e:  # pylint: disable=broad-exception-caught
            msg = f"{SmarterFormattedText.text('Encountered an error while attempting to establish AWS boto session without aws credentials', SmarterFormattedText.DARK_RED)}: {e}"
            logger.error(msg)

        if self._aws_session:
            msg = f"AWS boto session is {self.formatted_state_ready}"
            logger.debug(msg)
        else:
            msg = f"AWS boto session is {self.formatted_state_not_ready}"
            logger.error(msg)

        return self._aws_session

    @property
    def shared_resource_identifier(self) -> Optional[str]:
        """The prefix that the names of the platform's shared cloud resources have in common."""
        return self._shared_resource_identifier

    @property
    def environment(self) -> str:
        """The name of the environment, e.g. ``local``, ``alpha`` or ``prod``."""
        return self._environment

    @property
    def root_domain(self) -> str:
        """The root domain of the platform, e.g. ``example.com``."""
        return self._root_domain

    # --------------------------------------------------------------------------
    # AWS state functions
    # --------------------------------------------------------------------------
    @property
    def ready(self) -> bool:
        """
        Whether AWS accepts the credentials, i.e. whether :attr:`identity` could be read.

        The permissions of the identity are not verified, so a request can still be refused.
        """
        if not isinstance(self.identity, dict):
            return False
        return True

    @property
    def authentication_credentials_state(self) -> str:
        """Whether the constructor found credentials, as text that is formatted for the log."""
        if self.authentication_credentials_are_initialized:
            return self.formatted_state_ready
        else:
            return self.formatted_state_not_ready
