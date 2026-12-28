# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""
Configure how the platform sends email.

Smarter sends email to activate accounts, to reset passwords, to notify the administrator, and on behalf of LLMClients
that have an email action. Two backends are available, and :attr:`EmailSettings.subsystem_email_backend` selects one:

- ``smtp`` works with any mail server. It requires a host, a username and a password. If the platform runs on AWS, only
  the credentials must be set, because the host defaults to that of Amazon SES.
- ``ses`` calls the HTTPS api of Amazon SES with the pod's IAM role, so there is no password to store or rotate. It is
  the default of the Helm chart.

A minimal SMTP configuration in ``.env`` is:

.. code-block:: console

    SMARTER_SUBSYSTEM_SMTP_HOST=smtp.example.com
    SMARTER_SUBSYSTEM_SMTP_USERNAME=<username>
    SMARTER_SUBSYSTEM_SMTP_PASSWORD=<password>

The platform starts without a working email configuration, and logs each email that it can't send. The settings are read
by the email service, :mod:`smarter.apps.core.infrastructure.services.email`. Django's own ``EMAIL_*`` settings aren't
used.
"""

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
    """
    Declare the settings for outgoing email, and the address of the administrator.

    :class:`~smarter.common.conf.settings.Settings` inherits this class, so all fields are available from
    ``smarter_settings``:

    .. code-block:: python

        from smarter.common.conf import smarter_settings

        if smarter_settings.email_is_configured:
            sender = smarter_settings.subsystem_smtp_from_email

    The addresses and the SMTP host default to values that are based on the platform's domain and AWS region, which is
    why the class inherits :class:`~smarter.common.conf.settings.platform.PlatformSettings` and
    :class:`~smarter.common.conf.settings.aws.AwsSettings`. See :meth:`derive_email_defaults`.
    """

    platform_email_admin: EmailStr = Field(
        "admin@example.com",
        description="The administrator email address used for system notifications and alerts.",
        examples=["admin@example.com"],
        title="Administrator Email Address",
    )
    """
    The email address of the person or team that operates the platform.

    The platform sends its notifications to this address. Set it in every deployed environment, because nobody receives
    email at the default.

    Environment variable: ``SMARTER_PLATFORM_EMAIL_ADMIN``

    :type: EmailStr
    :default: ``"admin@example.com"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_email_admin")
    def validate_platform_email_admin(cls, v: Optional[EmailStr]) -> EmailStr:
        """
        Replace an empty :attr:`platform_email_admin` with the default.

        Pydantic verifies the format of the address afterwards.

        :param v: The value.
        :returns: The email address.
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
    The email address of the sender, on the root domain of the platform.

    The From address that recipients see is :attr:`subsystem_smtp_from_email`.

    Environment variable: ``SMARTER_SUBSYSTEM_SMTP_SENDER``

    :type: Optional[EmailStr]
    :default: ``admin@`` and the root domain, e.g. ``admin@example.com``. See :meth:`derive_email_defaults`.
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("subsystem_smtp_sender")
    def validate_subsystem_smtp_sender(cls, v: Optional[str]) -> str:
        """
        Verify that :attr:`subsystem_smtp_sender` is a string.

        Pydantic verifies the format of the address afterwards.

        :param v: The value, which :meth:`derive_email_defaults` has already set if it was empty.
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
        Set the sender, the From address and the SMTP host, unless they have a value.

        For a platform with the root domain ``example.com``, the subdomain ``platform`` and the AWS region
        ``us-east-1``, the defaults are:

        - :attr:`subsystem_smtp_sender`: ``admin@example.com``
        - :attr:`subsystem_smtp_from_email`: ``no-reply@platform.example.com``, or
          ``no-reply@<region subdomain>.platform.example.com`` if ``platform_region_subdomain`` is set. It is the domain
          that smarter-infrastructure verifies in Amazon SES, which refuses email from other domains.
        - :attr:`subsystem_smtp_host`: ``email-smtp.us-east-1.amazonaws.com``. Without a region, it stays None.

        :param data: The input data of all settings, before validation.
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
        Convert :attr:`subsystem_email_backend` to lower case, and verify that it is one of the two backends.

        :param v: The value.
        :returns: The backend, or the default if the value is empty.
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
    The From address that recipients of the platform's email see, with either backend.

    A mail server usually refuses to send email from a domain that it isn't configured for. With Amazon SES, the domain
    must be a verified identity.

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
    The host name of the SMTP server.

    The backend ``ses`` doesn't use it.

    Environment variable: ``SMARTER_SUBSYSTEM_SMTP_HOST``

    :type: Optional[str]
    :default: The endpoint of Amazon SES in ``aws_region``, e.g. ``email-smtp.us-east-1.amazonaws.com``, or None if the
        region isn't set
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("subsystem_smtp_from_email", "subsystem_smtp_host")
    def validate_subsystem_smtp_optional(cls, v: Optional[str]) -> Optional[str]:
        """
        Convert an empty value or a placeholder to None, for the sender's address and the host.

        A placeholder such as ``SET-ME-PLEASE`` would otherwise be used as a host name, and :attr:`smtp_is_configured`
        would be True.

        :param v: The value.
        :returns: The value without surrounding whitespace, or None.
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

    The backend ``ses`` doesn't use it.

    Amazon SES doesn't accept the secret access key of an IAM user. AWS derives the SMTP password from it, as described
    in `Obtaining Amazon SES SMTP credentials <https://docs.aws.amazon.com/ses/latest/dg/smtp-credentials.html>`__. Only
    the kinds of pod that send email receive this value.

    Environment variable: ``SMARTER_SUBSYSTEM_SMTP_PASSWORD``

    :type: Optional[SecretStr]
    :default: None
    :raises SmarterConfigurationError: If the value is not a SecretStr.
    """

    @before_field_validator("subsystem_smtp_password")
    def validate_subsystem_smtp_password(cls, v: Optional[SecretStr]) -> Optional[SecretStr]:
        """
        Convert an empty value or a placeholder of :attr:`subsystem_smtp_password` to None.

        :param v: The value.
        :returns: The password, or None.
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

    It must be consistent with the type of encryption: 587 for STARTTLS, :attr:`subsystem_smtp_use_tls`, and 465 for
    implicit TLS, :attr:`subsystem_smtp_use_ssl`. Many cloud providers block port 25.

    Environment variable: ``SMARTER_SUBSYSTEM_SMTP_PORT``

    :type: Optional[int]
    :default: 587
    :raises SmarterConfigurationError: If the value is not an integer from 1 to 65535.
    """

    @before_field_validator("subsystem_smtp_port")
    def validate_subsystem_smtp_port(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`subsystem_smtp_port` to an integer, and verify its range.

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
    Whether the SMTP server expects an encrypted connection from the beginning (implicit TLS), usually on port 465.

    The email service currently ignores this setting. It always opens an unencrypted connection, and encrypts it with
    STARTTLS if :attr:`subsystem_smtp_use_tls` is True. Use a server that supports STARTTLS, usually on port 587.

    Environment variable: ``SMARTER_SUBSYSTEM_SMTP_USE_SSL``

    :type: Optional[bool]
    :default: False
    """

    @before_field_validator("subsystem_smtp_use_ssl")
    def validate_subsystem_smtp_use_ssl(cls, v: Optional[Union[bool, str]]) -> bool:
        """
        Convert :attr:`subsystem_smtp_use_ssl` to a boolean.

        :param v: The value.
        :returns: True for ``true``, ``1``, ``yes`` and ``on``, regardless of case. The default if the value is empty.
            False for any other value.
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
    Whether to encrypt the connection to the SMTP server with STARTTLS, usually on port 587.

    The connection begins unencrypted, and is upgraded to TLS before the credentials are sent. If this setting is False,
    the password and the emails are sent in plain text.

    Environment variable: ``SMARTER_SUBSYSTEM_SMTP_USE_TLS``

    :type: Optional[bool]
    :default: True
    """

    @before_field_validator("subsystem_smtp_use_tls")
    def validate_subsystem_smtp_use_tls(cls, v: Optional[Union[bool, str]]) -> bool:
        """
        Convert :attr:`subsystem_smtp_use_tls` to a boolean.

        :param v: The value.
        :returns: True for ``true``, ``1``, ``yes`` and ``on``, regardless of case. The default if the value is empty.
            False for any other value.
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

    The backend ``ses`` doesn't use it.

    For Amazon SES, it is the access key id of an IAM user that has the permission ``ses:SendRawEmail``. Only the kinds
    of pod that send email receive this value.

    Environment variable: ``SMARTER_SUBSYSTEM_SMTP_USERNAME``

    :type: Optional[SecretStr]
    :default: None
    """

    @before_field_validator("subsystem_smtp_username")
    def validate_subsystem_smtp_username(cls, v: Optional[SecretStr]) -> Optional[SecretStr]:
        """
        Convert an empty value or a placeholder of :attr:`subsystem_smtp_username` to None.

        :param v: The value.
        :returns: The username, or None.
        """
        if v in THE_EMPTY_SET:
            v = field_default(cls, "subsystem_smtp_username")
        if is_missing_value(v):
            return None
        return v

    @cached_property
    def email_is_configured(self) -> bool:
        """
        Whether all settings that the selected backend requires have a value.

        For ``ses``, these are the From address and the AWS region. For ``smtp``, see :attr:`smtp_is_configured`. The
        value doesn't indicate whether the credentials are valid, because no connection is made.

        :type: bool
        """
        if self.subsystem_email_backend == "ses":
            required_fields = [self.subsystem_smtp_from_email, self.aws_region]
            return not any(is_missing_value(field) for field in required_fields)
        return self.smtp_is_configured

    @cached_property
    def smtp_is_configured(self) -> bool:
        """
        Whether the host, port, username, password and From address for SMTP all have a value.

        A mail server that doesn't require authentication is therefore considered not configured. Use
        :attr:`email_is_configured` to determine whether the platform can send email, because it takes the backend into
        account.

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
