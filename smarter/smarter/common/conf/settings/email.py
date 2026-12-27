# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""The email settings: the backend, SMTP and the address of the administrator."""

from functools import cached_property
from typing import Annotated, Literal, Optional, Union

from pydantic import EmailStr, Field, SecretStr, model_validator

from smarter.common.conf.const import THE_EMPTY_SET
from smarter.common.conf.credentials import HeldBy
from smarter.common.conf.env import is_missing_value
from smarter.common.conf.util import (
    before_field_validator,
    field_default,
    input_value,
    parse_int_setting,
    with_derived_default,
)
from smarter.common.const import SmarterPodCapabilities
from smarter.common.exceptions import SmarterConfigurationError

from .aws import AwsSettings
from .platform import PlatformSettings


class EmailSettings(AwsSettings, PlatformSettings):
    """The settings for sending email, and the address of the administrator."""

    platform_email_admin: EmailStr = Field(
        "admin@example.com",
        description="The administrator email address used for system notifications and alerts.",
        examples=["admin@example.com"],
        title="Administrator Email Address",
    )
    """
    The email address of the administrator, who receives system notifications.

    Environment variable: ``SMARTER_PLATFORM_EMAIL_ADMIN``

    :type: EmailStr
    :default: ``"admin@example.com"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_email_admin")
    def validate_platform_email_admin(cls, v: Optional[EmailStr]) -> EmailStr:
        """
        Validate :attr:`platform_email_admin`.

        :param v: The value.
        :returns: The email address, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_email_admin")
        if not isinstance(v, str):
            raise SmarterConfigurationError(f"email_admin is not a valid EmailStr: {v}")
        return v

    subsystem_smtp_sender: Optional[EmailStr] = Field(
        None,
        description="The sender email address for SMTP emails.",
        examples=["sender@example.com"],
        title="SMTP Sender Email Address",
    )
    """
    The email address of the sender.

    Environment variable: ``SMARTER_SUBSYSTEM_SMTP_SENDER``

    :type: Optional[EmailStr]
    :default: ``admin@`` and the root domain. See :meth:`derive_email_defaults`.
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("subsystem_smtp_sender")
    def validate_subsystem_smtp_sender(cls, v: Optional[str]) -> str:
        """
        Validate :attr:`subsystem_smtp_sender`.

        :param v: The value.
        :returns: The email address.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if not isinstance(v, str):
            raise SmarterConfigurationError(f"smtp_sender of type {type(v)} is not a str: {v}")
        return v

    @model_validator(mode="before")
    @classmethod
    def derive_email_defaults(cls, data: object) -> object:
        """
        Derive the defaults of the sender, the From address and the SMTP server.

        The SMTP server is the endpoint of Amazon SES in ``aws_region``, if the region is set.

        :param data: The input data.
        :returns: The data, including the derived defaults.
        """
        root_domain = input_value(cls, data, "platform_root_domain")
        sender = f"admin@{root_domain}"
        data = with_derived_default(data, "subsystem_smtp_sender", sender)
        subdomain = input_value(cls, data, "platform_subdomain")
        region_subdomain = input_value(cls, data, "platform_region_subdomain")
        if not is_missing_value(region_subdomain):
            # the platform's domain, whose SES identity smarter-infrastructure verifies
            subdomain = f"{region_subdomain}.{subdomain}"
        from_email = f"no-reply@{subdomain}.{root_domain}"
        data = with_derived_default(data, "subsystem_smtp_from_email", from_email)
        aws_region = input_value(cls, data, "aws_region")
        if is_missing_value(aws_region):
            return data
        host = f"email-smtp.{aws_region}.amazonaws.com"
        return with_derived_default(data, "subsystem_smtp_host", host)

    subsystem_email_backend: Literal["smtp", "ses"] = Field(
        "smtp",
        description="How the platform sends email: smtp, to any SMTP server, or ses, with AWS Simple Email Service's HTTPS api.",
        examples=["smtp", "ses"],
        title="Email Backend",
    )
    """
    The method with which the platform sends email.

    - ``smtp``: an SMTP server, which the ``subsystem_smtp_*`` settings specify.
    - ``ses``: the HTTPS api of Amazon SES, authenticated with the IAM role of the pod. It requires neither a password
      nor access to an SMTP port, which the network policies of the Helm chart may block (ADR-038). The role needs the
      permission ``ses:SendRawEmail``, and the domain of the From address must be a verified identity in SES. This is
      the default of the Helm chart.

    Environment variable: ``SMARTER_SUBSYSTEM_EMAIL_BACKEND``

    :type: Literal["smtp", "ses"]
    :default: ``"smtp"``
    :raises SmarterConfigurationError: If the value is neither ``smtp`` nor ``ses``.
    """

    @before_field_validator("subsystem_email_backend")
    def validate_subsystem_email_backend(cls, v: Optional[str]) -> str:
        """
        Validate :attr:`subsystem_email_backend`.

        :param v: The value.
        :returns: The backend in lower case, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is neither ``smtp`` nor ``ses``.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "subsystem_email_backend")
        if not isinstance(v, str):
            raise SmarterConfigurationError(f"email_backend of type {type(v)} is not a str.")
        backend = v.strip().lower()
        if backend not in ("smtp", "ses"):
            raise SmarterConfigurationError(f"email_backend must be smtp or ses, not {backend!r}.")
        return backend

    subsystem_smtp_from_email: Optional[str] = Field(
        None,
        description="The From address of outgoing email. Set with SMARTER_SUBSYSTEM_SMTP_FROM_EMAIL.",
        examples=["no-reply@example.com"],
        title="SMTP From Address",
    )
    """
    The From address of outgoing email, which applies to both backends.

    Environment variable: ``SMARTER_SUBSYSTEM_SMTP_FROM_EMAIL``

    :type: Optional[str]
    :default: ``no-reply@`` and the domain of the platform, e.g. ``no-reply@platform.example.com``. See
        :meth:`derive_email_defaults`.
    :raises SmarterConfigurationError: If the value is not a string.
    """

    subsystem_smtp_host: Optional[str] = Field(
        None,
        description="The SMTP server. Set with SMARTER_SUBSYSTEM_SMTP_HOST.",
        examples=["email-smtp.us-east-1.amazonaws.com"],
        title="SMTP Host",
    )
    """
    The host of the SMTP server.

    Environment variable: ``SMARTER_SUBSYSTEM_SMTP_HOST``

    :type: Optional[str]
    :default: The endpoint of Amazon SES in ``aws_region``, e.g. ``email-smtp.us-east-1.amazonaws.com``, or None if the
        region isn't set
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("subsystem_smtp_from_email", "subsystem_smtp_host")
    def validate_subsystem_smtp_optional(cls, v: Optional[str]) -> Optional[str]:
        """
        Validate :attr:`subsystem_smtp_from_email` and :attr:`subsystem_smtp_host`.

        :param v: The value.
        :returns: The value, or None if it is empty or a placeholder.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if is_missing_value(v):
            return None
        if not isinstance(v, str):
            raise SmarterConfigurationError(f"of type {type(v)} is not a str.")
        return v.strip()

    subsystem_smtp_password: Annotated[Optional[SecretStr], HeldBy(*SmarterPodCapabilities.email)] = Field(
        None,
        description="The SMTP password for authentication. Assumed to be an AWS SES-generated IAM keypair secret.",
        examples=["your-smtp-password"],
        title="SMTP Password",
    )
    """
    The password for the SMTP server.

    For Amazon SES, it is derived from the secret access key of an IAM user.

    Environment variable: ``SMARTER_SUBSYSTEM_SMTP_PASSWORD``

    :type: Optional[SecretStr]
    :default: None
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("subsystem_smtp_password")
    def validate_subsystem_smtp_password(cls, v: Optional[SecretStr]) -> Optional[SecretStr]:
        """
        Validate :attr:`subsystem_smtp_password`.

        :param v: The value.
        :returns: The password, or None if the value is empty or a placeholder.
        :raises SmarterConfigurationError: If the value is not a SecretStr.
        """
        if v in THE_EMPTY_SET:
            v = field_default(cls, "subsystem_smtp_password")
        if is_missing_value(v):
            return None

        if not isinstance(v, SecretStr):
            raise SmarterConfigurationError(f"smtp_password of type {type(v)} is not a SecretStr")
        return v

    subsystem_smtp_port: Optional[int] = Field(
        587,
        description="The SMTP port for sending emails.",
        examples=[25, 465, 587],
        title="SMTP Port Number",
    )
    """
    The TCP port of the SMTP server.

    Environment variable: ``SMARTER_SUBSYSTEM_SMTP_PORT``

    :type: Optional[int]
    :default: 587
    :raises SmarterConfigurationError: If the value is not an integer from 1 to 65535.
    """

    @before_field_validator("subsystem_smtp_port")
    def validate_subsystem_smtp_port(cls, v: Optional[Union[int, str]]) -> int:
        """
        Validate :attr:`subsystem_smtp_port`.

        :param v: The value.
        :returns: The port, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not an integer from 1 to 65535.
        """
        return parse_int_setting(
            "subsystem_smtp_port", v, field_default(cls, "subsystem_smtp_port"), minimum=1, maximum=65535
        )

    subsystem_smtp_use_ssl: Optional[bool] = Field(
        False,
        description="Whether to use SSL for SMTP connections.",
        examples=[True, False],
        title="SMTP Use SSL",
    )
    """
    Whether to connect to the SMTP server with implicit TLS, usually on port 465.

    Environment variable: ``SMARTER_SUBSYSTEM_SMTP_USE_SSL``

    :type: Optional[bool]
    :default: False
    """

    @before_field_validator("subsystem_smtp_use_ssl")
    def validate_subsystem_smtp_use_ssl(cls, v: Optional[Union[bool, str]]) -> bool:
        """
        Validate :attr:`subsystem_smtp_use_ssl`.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        """
        if isinstance(v, bool):
            return v
        if v in THE_EMPTY_SET:
            return field_default(cls, "subsystem_smtp_use_ssl")
        return str(v).lower() in ["true", "1", "yes", "on"]

    subsystem_smtp_use_tls: Optional[bool] = Field(
        True,
        description="Whether to use TLS for SMTP connections.",
        examples=[True, False],
        title="SMTP Use TLS",
    )
    """
    Whether to upgrade the SMTP connection to TLS with STARTTLS, usually on port 587.

    Environment variable: ``SMARTER_SUBSYSTEM_SMTP_USE_TLS``

    :type: Optional[bool]
    :default: True
    """

    @before_field_validator("subsystem_smtp_use_tls")
    def validate_subsystem_smtp_use_tls(cls, v: Optional[Union[bool, str]]) -> bool:
        """
        Validate :attr:`subsystem_smtp_use_tls`.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        """
        if isinstance(v, bool):
            return v
        if v in THE_EMPTY_SET:
            return field_default(cls, "subsystem_smtp_use_tls")
        return str(v).lower() in ["true", "1", "yes", "on"]

    subsystem_smtp_username: Annotated[Optional[SecretStr], HeldBy(*SmarterPodCapabilities.email)] = Field(
        None,
        description="The SMTP username for authentication. Assumed to be an AWS SES-generatred IAM keypair username.",
        examples=["your-smtp-username"],
        title="SMTP Username",
    )
    """
    The username for the SMTP server.

    For Amazon SES, it is the access key id of an IAM user.

    Environment variable: ``SMARTER_SUBSYSTEM_SMTP_USERNAME``

    :type: Optional[SecretStr]
    :default: None
    """

    @before_field_validator("subsystem_smtp_username")
    def validate_subsystem_smtp_username(cls, v: Optional[SecretStr]) -> Optional[SecretStr]:
        """
        Validate :attr:`subsystem_smtp_username`.

        :param v: The value.
        :returns: The username, or None if the value is empty or a placeholder.
        """
        if v in THE_EMPTY_SET:
            v = field_default(cls, "subsystem_smtp_username")
        if is_missing_value(v):
            return None
        return v

    @cached_property
    def email_is_configured(self) -> bool:
        """
        Whether the settings that :attr:`subsystem_email_backend` requires are set.

        For ``ses``, these are the From address and the AWS region. For ``smtp``, see :attr:`smtp_is_configured`.

        :type: bool
        """
        if self.subsystem_email_backend == "ses":
            required_fields = [self.subsystem_smtp_from_email, self.aws_region]
            return not any(is_missing_value(field) for field in required_fields)
        return self.smtp_is_configured

    @cached_property
    def smtp_is_configured(self) -> bool:
        """
        Whether the host, port, username, password and From address for SMTP are all set.

        :type: bool
        """
        required_fields = [
            self.subsystem_smtp_host,
            self.subsystem_smtp_port,
            self.subsystem_smtp_username,
            self.subsystem_smtp_password,
            self.subsystem_smtp_from_email,
        ]
        return not any(is_missing_value(field) for field in required_fields)


__all__ = ["EmailSettings"]
