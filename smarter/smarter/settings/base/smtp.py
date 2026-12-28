"""
The configuration of the SMTP server, as Django settings.

**To configure email, set the** ``SMARTER_SUBSYSTEM_SMTP_*`` **environment variables, not these settings.** The email
service, :mod:`smarter.apps.core.infrastructure.services.email`, reads ``smarter_settings`` directly. Only the
diagnostics that are logged at startup read these settings, so overriding one, e.g. with ``DJANGO_SMTP_HOST``, changes
the log but not how email is sent.

They aren't Django's own email settings, which begin with ``EMAIL_`` and which Smarter doesn't use. See
:mod:`smarter.common.conf.settings.email`.
"""

from smarter.common.conf import smarter_settings

SMTP_SENDER = smarter_settings.subsystem_smtp_sender
"""
The domain that email is sent from, from ``smarter_settings.subsystem_smtp_sender``.

The modules of the environments replace an empty value with the platform's domain.
"""

SMTP_FROM_EMAIL = smarter_settings.subsystem_smtp_from_email
"""
The sender's address, from ``smarter_settings.subsystem_smtp_from_email``.

The modules of the environments replace an empty value with ``no-reply@`` and :data:`SMTP_SENDER`.
"""

SMTP_HOST = smarter_settings.subsystem_smtp_host
"""The host name of the SMTP server, from ``smarter_settings.subsystem_smtp_host``."""

SMTP_PASSWORD = (
    smarter_settings.subsystem_smtp_password.get_secret_value()
    if (
        smarter_settings.subsystem_smtp_password
        and getattr(smarter_settings.subsystem_smtp_password, "_secret_value", None) is not None
    )
    else None
)
"""
The password for the SMTP server, from ``smarter_settings.subsystem_smtp_password``.

For AWS SES, it is the SMTP password that SES generates, not the secret access key of an IAM user. It is a credential
and must not be logged.
"""

SMTP_PORT = smarter_settings.subsystem_smtp_port
"""The port of the SMTP server, from ``smarter_settings.subsystem_smtp_port``."""

SMTP_USE_SSL = smarter_settings.subsystem_smtp_use_ssl
"""
Whether SSL is configured, from ``smarter_settings.subsystem_smtp_use_ssl``.

The email service ignores it. Only :data:`SMTP_USE_TLS` corresponds to a setting that affects the connection.
"""

SMTP_USE_TLS = smarter_settings.subsystem_smtp_use_tls
"""Whether the connection to the SMTP server is encrypted with TLS, from ``smarter_settings.subsystem_smtp_use_tls``."""

SMTP_USERNAME = (
    smarter_settings.subsystem_smtp_username.get_secret_value()
    if (
        smarter_settings.subsystem_smtp_username
        and getattr(smarter_settings.subsystem_smtp_username, "_secret_value", None) is not None
    )
    else None
)
"""
The username for the SMTP server, from ``smarter_settings.subsystem_smtp_username``.

For AWS SES, it is the SMTP username that belongs to :data:`SMTP_PASSWORD`.
"""
