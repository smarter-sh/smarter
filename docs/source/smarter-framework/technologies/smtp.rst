SMTP Email Support
======================

The Smarter framework sends email with the email service of the
:doc:`infrastructure services <infrastructure>`, in one of two ways, which
``SMARTER_SUBSYSTEM_EMAIL_BACKEND`` chooses:

- ``smtp``, the default: :class:`~smarter.apps.core.infrastructure.services.email.SMTPEmailService`, with
  any SMTP server, so email does not depend on the cloud provider. Local development uses it.
- ``ses``: :class:`~smarter.apps.core.infrastructure.providers.aws.email.SESEmailService`, with AWS Simple
  Email Service's HTTPS api and the pod's own IAM role. No password is held, and no port but 443 is
  needed, so the :doc:`egress proxy <../smarter-on-kubernetes/egress-proxy>` carries it like any other
  AWS call (:doc:`ADR-038 </adr/038-tool-isolation-and-egress>`, decision 2). The Helm chart sets it.


Configuration
--------------

SMTP is optional, locally and in production. Without SMTP credentials the platform runs, but no
email is sent: each email that is not sent logs a console error that names it, its recipients, and
the settings below. ``smarter_settings.smtp_is_configured`` is True once the username, password,
host and port are all set, and none is a placeholder such as ``SET-ME-PLEASE``.

Set the following environment variables to configure SMTP email sending. These will
be consumed by :doc:`../developer-reference/smarter-settings`.

.. code-block:: bash

  SMTP_SENDER=local.platform.smarter.sh
  SMTP_PASSWORD=<YOUR_SMTP_PASSWORD (AWS_SES_SMTP_PASSWORD)>
  SMTP_USERNAME=<YOUR_SMTP_USERNAME (AWS_SES_SMTP_USERNAME)>
  SMTP_HOST=email-smtp.us-east-1.amazonaws.com
  SMTP_PORT=587
  SMTP_USE_TLS=True
  SMTP_FROM_EMAIL=no-reply@platform.example.com

``SMTP_HOST`` defaults to the AWS Simple Email Service endpoint of ``AWS_REGION``,
``email-smtp.<AWS_REGION>.amazonaws.com``, and ``SMTP_FROM_EMAIL`` defaults to ``no-reply@`` the
platform's domain.

Also see :doc:`Production Deployment <../../smarter-platform/installation/production-deployment>` for configuring
AWS Simple Email Service (SES) as your SMTP provider.

With ``ses``, the SMTP settings are unused. ``smarter_settings.email_is_configured`` is True once
``SMTP_FROM_EMAIL`` and ``AWS_REGION`` are set; the From address's domain must be a verified SES identity
in that region. Each pod that sends email (the app, both workers, the init Job and the backup Job)
needs ``ses:SendRawEmail`` on its IAM role, which smarter-infrastructure grants. SES's refusals are
logged by their error code only, because their messages can quote the recipients' addresses.

Basic Usage
-----------

.. code-block:: python

  from smarter.apps.core.infrastructure.services import infrastructure

  infrastructure.email.send_email(
      subject="Welcome!",
      body="Hello and welcome to Smarter.",
      to="user@example.com",
      html=True,
      from_email="support@smarter.com"
  )

Each email is blind copied to the platform's admin, ``SMARTER_PLATFORM_EMAIL_ADMIN``. The copy is added
to the SMTP envelope, or SES's destinations, only, so recipients never see the admin's address. Emails that carry a
secret, such as a password reset link, an account activation link, or a new user's password,
pass ``bcc_admin=False``, so that only their recipient receives them.

Delivery failures are logged, and sent as the ``email_failed`` signal, rather than raised, so
that email never breaks the request that sends it. In the unit tests, nothing is sent, so that
tests never email real people. Tests can replace the service with
:class:`~smarter.apps.core.infrastructure.services.email.InMemoryEmailService`, whose ``outbox``
holds what was sent.

Technical Reference
-------------------

.. autoclass:: smarter.apps.core.infrastructure.services.email.EmailService
    :members:
    :undoc-members:
    :show-inheritance:
    :exclude-members: __init__
    :no-index:

.. autoclass:: smarter.apps.core.infrastructure.services.email.SMTPEmailService
    :members:
    :undoc-members:
    :show-inheritance:
    :exclude-members: __init__
    :no-index:

.. autoclass:: smarter.apps.core.infrastructure.providers.aws.email.SESEmailService
    :members:
    :undoc-members:
    :show-inheritance:
    :exclude-members: __init__
    :no-index:
