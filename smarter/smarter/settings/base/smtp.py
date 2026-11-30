"""SMTP settings for the email that Smarter sends."""

from smarter.common.conf import smarter_settings

SMTP_SENDER = smarter_settings.subsystem_smtp_sender
"""
The default sender email address for outgoing emails from Smarter.

This is derived from smarter_settings.

See:

    - https://docs.djangoproject.com/en/6.0/topics/email/
    - smarter_settings.subsystem_smtp_sender
"""

SMTP_FROM_EMAIL = smarter_settings.subsystem_smtp_from_email
"""
The default "from" email address for outgoing emails from Smarter.

This is derived from smarter_settings.

See:

    - https://docs.djangoproject.com/en/6.0/topics/email/
    - smarter_settings.subsystem_smtp_from_email
"""

SMTP_HOST = smarter_settings.subsystem_smtp_host
"""
The SMTP host for outgoing emails from Smarter.

This is derived from smarter_settings.

See:
    - https://docs.djangoproject.com/en/6.0/topics/email/
    - smarter_settings.subsystem_smtp_host
"""

SMTP_PASSWORD = (
    smarter_settings.subsystem_smtp_password.get_secret_value()
    if (
        smarter_settings.subsystem_smtp_password
        and getattr(smarter_settings.subsystem_smtp_password, "_secret_value", None) is not None
    )
    else None
)
"""
The SMTP password for outgoing emails from Smarter.

This is derived from smarter_settings.
When using AWS SES as the SMTP service, this is the SMTP password generated from the AWS SES console.
Note that this is NOT the AWS secret access key, nor is it the AWS IAM user password.

This credential is created for you when using the Smarter Terraform scripts to deploy
the Smarter cloud platform with AWS SES as the SMTP service.

For production deployments the chain of custody should be:

Kubernetes Secret -> environment variable -> smarter_settings -> Django SMTP_PASSWORD.

See:

    - https://docs.djangoproject.com/en/6.0/topics/email/
    - https://github.com/smarter-sh/smarter-infrastructure
    - smarter_settings.subsystem_smtp_password
"""

SMTP_PORT = smarter_settings.subsystem_smtp_port
"""
The SMTP port for outgoing emails from Smarter.

This is derived from smarter_settings.

See:
    - https://docs.djangoproject.com/en/6.0/topics/email/
    - smarter_settings.subsystem_smtp_port
"""

SMTP_USE_SSL = smarter_settings.subsystem_smtp_use_ssl
"""
A boolean that specifies whether to use SSL for SMTP connections in Smarter.

This is derived from smarter_settings.

See:

    - https://docs.djangoproject.com/en/6.0/topics/email/
    - smarter_settings.subsystem_smtp_use_ssl
"""

SMTP_USE_TLS = smarter_settings.subsystem_smtp_use_tls
"""
A boolean that specifies whether to use TLS for SMTP connections in Smarter.

This is derived from smarter_settings.

See:
    - https://docs.djangoproject.com/en/6.0/topics/email/
    - smarter_settings.subsystem_smtp_use_tls
"""

SMTP_USERNAME = (
    smarter_settings.subsystem_smtp_username.get_secret_value()
    if (
        smarter_settings.subsystem_smtp_username
        and getattr(smarter_settings.subsystem_smtp_username, "_secret_value", None) is not None
    )
    else None
)
"""
The SMTP username for outgoing emails from Smarter.

This is derived from smarter_settings.
When using AWS SES as the SMTP service, this is the SMTP password generated from the AWS SES console.
Note that this is NOT the AWS secret access key, nor is it the AWS IAM user password.

This credential is created for you when using the Smarter Terraform scripts to deploy
the Smarter cloud platform with AWS SES as the SMTP service.

For production deployments the chain of custody should be:

Kubernetes Secret -> environment variable -> smarter_settings -> Django SMTP_PASSWORD.

See:

    - https://docs.djangoproject.com/en/6.0/topics/email/
    - https://github.com/smarter-sh/smarter-infrastructure
    - smarter_settings.subsystem_smtp_username
"""
