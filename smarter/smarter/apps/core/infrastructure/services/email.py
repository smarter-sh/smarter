"""
The email service: how the platform sends email, such as account activations, password resets and notices.

Every part of the platform that sends email calls :meth:`EmailService.send_email`. The operator chooses how it is
delivered, with ``smarter_settings.subsystem_email_backend``:

- ``smtp``, the default: any SMTP server (:class:`SMTPEmailService`);
- ``ses``: the HTTPS API of AWS Simple Email Service, with the IAM role of the pod and no password
  (:class:`~smarter.apps.core.infrastructure.providers.aws.email.SESEmailService`, issue #1085).

**How it works**

.. code-block:: python

    from smarter.apps.core.infrastructure.services import EmailAttachment, infrastructure

    attachment = EmailAttachment(filename="job.log", content=log.encode("utf-8"))
    sent = infrastructure.email.send_email(
        subject="Job log", body="<p>Attached.</p>", to="ops@example.com", html=True, attachments=[attachment]
    )

1. :meth:`EmailService.validate_mail_list` removes the invalid recipients.
2. :meth:`EmailService.message` builds the message, and :meth:`EmailService.admin_bcc` adds a blind copy to the
   platform's admin.
3. The backend's ``_deliver()`` sends the message.
4. The service sends the ``email_sent`` or the ``email_failed`` signal, which is logged.

**Rules**

- **Email never breaks the caller.** A failure is logged, and ``send_email()`` returns False.
- **Email is optional.** Without a configured backend, each email that is not sent is logged, with instructions.
- **Addresses are never logged in full.** :func:`masked_recipients` masks them.
- **An email that contains a secret is not copied to the admin.** Its caller passes ``bcc_admin=False``.

Tests install :class:`InMemoryEmailService` with :func:`configure_email`.
"""

import smtplib
from abc import abstractmethod
from dataclasses import dataclass, field
from email import encoders
from email.message import Message
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Callable, Iterable, List, Optional, Union

from smarter.apps.core.infrastructure.const import InfrastructureServiceNames
from smarter.apps.core.infrastructure.exceptions import EmailServiceError
from smarter.apps.core.infrastructure.signals import email_failed, email_sent
from smarter.common.conf import smarter_settings
from smarter.common.helpers.console_helpers import SmarterFormattedText
from smarter.common.utils import mask_email
from smarter.lib import logging
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.unittest import running_unit_tests

from .base import InfrastructureService

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.INFRASTRUCTURE_LOGGING])

SMTP_ERRORS = (
    smtplib.SMTPDataError,
    smtplib.SMTPAuthenticationError,
    smtplib.SMTPConnectError,
    smtplib.SMTPHeloError,
    smtplib.SMTPRecipientsRefused,
    smtplib.SMTPSenderRefused,
    smtplib.SMTPServerDisconnected,
    smtplib.SMTPNotSupportedError,
)


def masked_recipients(recipients: Union[str, Iterable[str], None]) -> list[str]:
    """
    Mask email addresses for the log, with :func:`~smarter.common.utils.mask_email`.

    Smarter's logs never contain a person's complete email address. The masked form, e.g. ``j****@example.com``, still
    distinguishes recipients by their first character and domain.

    :param recipients: An address, several addresses, or None.
    :returns: The masked addresses, in the original order, or an empty list for None.
    """
    if recipients is None:
        return []
    if isinstance(recipients, str):
        addresses = [recipients]
    else:
        addresses = list(recipients)
    masked = []
    for address in addresses:
        masked.append(mask_email(str(address)))
    return masked


@dataclass(frozen=True)
class EmailAttachment:
    """
    A file to attach to an email, held in memory.

    The caller creates one for each file, and passes them to :meth:`EmailService.send_email`. ``EmailService.message()``
    converts each to a part of the message with :meth:`mime_part`. Base64 encoding adds a third to the size, which
    counts towards the limit of the mail server.

    **Fields**

    - ``filename``: the name that the recipient sees.
    - ``content``: the file's bytes. Encode text first, e.g. ``log.encode("utf-8")``.
    - ``content_type``: the MIME type, which determines how the recipient's program opens the file. The default is
      ``text/plain``.
    """

    filename: str
    """The file's name, as the recipient sees it."""

    content: bytes
    """The file's contents."""

    content_type: str = "text/plain"
    """The file's MIME type, e.g. ``text/plain`` or ``application/gzip``."""

    def mime_part(self) -> MIMEBase:
        """
        Return the attachment as a base64-encoded MIME part.

        :returns: The MIME part, with a ``Content-Disposition: attachment`` header.
        """
        maintype, _, subtype = self.content_type.partition("/")
        part = MIMEBase(maintype, subtype or "octet-stream")
        part.set_payload(self.content)
        encoders.encode_base64(part)
        part.add_header("Content-Disposition", "attachment", filename=self.filename)
        return part


class EmailService(InfrastructureService):
    """
    The platform's outgoing email, regardless of the backend that delivers it.

    :data:`smarter.apps.core.infrastructure.services.infrastructure` ``.email`` returns the service, and callers need
    only :meth:`send_email`. This class validates the recipients, builds the message, adds the admin's blind copy and
    reports the result. A subclass implements :attr:`ready` and ``_deliver()``, and can override :meth:`log_not_sent` to
    explain how to configure its backend.

    The implementations are :class:`SMTPEmailService`,
    :class:`~smarter.apps.core.infrastructure.providers.aws.email.SESEmailService` and :class:`InMemoryEmailService`.
    """

    service_name = InfrastructureServiceNames.EMAIL
    error_class = EmailServiceError

    @abstractmethod
    def _deliver(self, message: MIMEMultipart, recipients: list[str], bcc: list[str]) -> None:
        """
        Deliver a message to its recipients and to those of the blind copy.

        The addresses of the blind copy belong only to the envelope. They are not in the message's headers, so no
        recipient sees them.

        :param message: The message, with all its headers.
        :param recipients: The addresses in the ``To`` header.
        :param bcc: The addresses of the blind copy, or an empty list.
        :raises Exception: If the message cannot be delivered. :meth:`send_email` handles it.
        """

    @staticmethod
    def validate_mail_list(emails: Union[str, List[str]], quiet: bool = False) -> Optional[List[str]]:
        """
        Return the valid addresses of a list, and log the invalid ones, masked.

        :param emails: An email address, or a list of them.
        :param quiet: True to omit the log messages about invalid addresses.
        :returns: The valid addresses, or None if there are none.
        """
        if isinstance(emails, str):
            mailto_list = [emails]
        elif isinstance(emails, list):
            mailto_list = emails
        else:
            logger.warning(
                "invalid email address list provided: %s",
                type(emails),
            )
            return None

        valid_emails = [email for email in mailto_list if SmarterValidator.is_valid_email(email)]
        invalid_emails = set(mailto_list) - set(valid_emails)
        if invalid_emails and not quiet:
            logger.warning(
                "invalid email addresses were found in send list: %s",
                masked_recipients(invalid_emails),
            )
        if not valid_emails:
            if not quiet:
                logger.warning(
                    "no valid email addresses found in send list",
                )
            return None
        return valid_emails

    # pylint: disable=too-many-arguments
    def message(
        self,
        subject: str,
        body: str,
        to: list[str],
        html: bool = False,
        from_email=None,
        attachments: Optional[List[EmailAttachment]] = None,
        headers: Optional[dict[str, str]] = None,
    ) -> MIMEMultipart:
        """
        Build a message.

        A message with attachments is ``multipart/mixed``, with the body as its first part, and one without is
        ``multipart/alternative``. The message has no ``Bcc`` header: :meth:`_deliver` adds the blind copy to the
        envelope.

        :param subject: The subject.
        :param body: The body.
        :param to: The recipients, for the ``To`` header.
        :param html: True if the body is HTML, or False if it is plain text.
        :param from_email: The sender, or None for ``smarter_settings.subsystem_smtp_from_email``.
        :param attachments: The files to attach, or None.
        :param headers: Additional headers, e.g. ``List-Unsubscribe``, which are added after the standard ones.
        :returns: The message.
        """
        message = MIMEMultipart("mixed" if attachments else "alternative")
        message["Subject"] = subject
        sender = from_email or smarter_settings.subsystem_smtp_from_email or ""
        message["From"] = sender
        message["To"] = ", ".join(to)
        for name, value in (headers or {}).items():
            message[name] = value
        message.attach(MIMEText(body, "html") if html else MIMEText(body))
        for attachment in attachments or []:
            message.attach(attachment.mime_part())
        return message

    def log_not_sent(self, subject: str, to: Union[str, List[str]]) -> None:
        """
        Log an email that was not sent because the service is not ready.

        :param subject: The email's subject.
        :param to: The email's recipients, which are logged masked.
        """
        logger.warning(
            "%s is not configured. Would have sent '%s' to: %s",
            self,
            subject,
            masked_recipients(to),
        )

    @staticmethod
    def admin_bcc(recipients: list[str]) -> list[str]:
        """
        Return the address of the blind copy: the platform's admin, ``smarter_settings.platform_email_admin``.

        :param recipients: The recipients of the email.
        :returns: The admin's address, or an empty list if it is missing or invalid, or the admin is already a
            recipient.
        """
        admin = smarter_settings.platform_email_admin
        if not admin or not SmarterValidator.is_valid_email(str(admin)):
            return []
        if str(admin).lower() in {recipient.lower() for recipient in recipients}:
            return []
        return [str(admin)]

    # pylint: disable=too-many-arguments
    def send_email(
        self,
        subject: str,
        body: str,
        to: Union[str, List[str]],
        html: bool = False,
        from_email: Optional[str] = None,
        quiet: bool = False,
        bcc_admin: bool = True,
        attachments: Optional[List[EmailAttachment]] = None,
        headers: Optional[dict[str, str]] = None,
    ) -> bool:
        """
        Send an email, and return whether it was sent.

        A failure does not raise an exception, so that email never breaks the request that sends it. The ``email_sent``
        or ``email_failed`` signal reports the result (:mod:`smarter.apps.core.infrastructure.signals`), and the log
        contains only masked addresses.

        :param subject: The subject.
        :param body: The body.
        :param to: The recipient or recipients. Invalid addresses are removed.
        :param html: True if the body is HTML, or False if it is plain text.
        :param from_email: The sender, or None for ``smarter_settings.subsystem_smtp_from_email``.
        :param quiet: True to send nothing, and only log at debug level what would have been sent.
        :param bcc_admin: Whether to send a blind copy to the platform's admin,
            ``smarter_settings.platform_email_admin``. Pass False for an email that contains a secret, such as a
            password reset link, which only its recipient may see.
        :param attachments: The files to attach. The mail server limits the size of the whole message, e.g. to 10 MB for
            AWS Simple Email Service.
        :param headers: Additional headers, e.g. ``{"List-Unsubscribe": "<https://...>"}``.
        :returns: True if the backend accepted the email, or False if it was not sent.
        """
        if not self.ready:
            if not quiet:
                self.log_not_sent(subject, to)
            return False

        recipients = self.validate_mail_list(emails=to, quiet=quiet)
        if not recipients:
            return False
        logged_recipients = masked_recipients(recipients)
        if quiet:
            logger.debug(
                "quiet mode. Would have sent '%s' to: %s",
                subject,
                logged_recipients,
            )
            return False

        message = self.message(
            subject, body, recipients, html=html, from_email=from_email, attachments=attachments, headers=headers
        )
        bcc = self.admin_bcc(recipients) if bcc_admin else []
        try:
            self._deliver(message, recipients, bcc)
        # pylint: disable=broad-except
        except Exception as e:
            # never the sender's address: send_email() accepts any from_email.
            self.send(email_failed, subject=subject, recipients=recipients, error=str(e))
            return False
        self.send(email_sent, subject=subject, recipients=recipients)
        return True


class SMTPEmailService(EmailService):
    """
    Email that is delivered by an SMTP server, the default backend.

    :func:`default_email_service` creates it when ``smarter_settings.subsystem_email_backend`` is ``smtp``. The
    ``subsystem_smtp_*`` settings contain the server's host and port, the credentials, the sender, and whether to use
    TLS. A connection is opened for each email.

    In the unit tests the service is never ready, so that a test cannot email a real person, unless ``allow_in_tests``
    is True.

    :param allow_in_tests: True to deliver email in the unit tests, normally with a fake ``smtp_class``.
    :param smtp_class: The class of the SMTP client. A test passes a fake.
    """

    def __init__(self, allow_in_tests: bool = False, smtp_class: Callable[..., smtplib.SMTP] = smtplib.SMTP, **kwargs):
        super().__init__(provider_name="smtp", **kwargs)
        self.allow_in_tests = allow_in_tests
        self.smtp_class = smtp_class

    @property
    def ready(self) -> bool:
        """Whether SMTP is configured.

        Always False in the unit tests, unless ``allow_in_tests``.
        """
        if running_unit_tests() and not self.allow_in_tests:
            return False
        return bool(smarter_settings.smtp_is_configured)

    def log_not_sent(self, subject: str, to: Union[str, List[str]]) -> None:
        """
        Log an email that was not sent, with instructions for configuring SMTP.

        SMTP is optional, so a missing configuration is logged for each email rather than raised. In the unit tests, a
        one-line warning replaces the instructions.

        :param subject: The email's subject.
        :param to: The email's recipients, which are logged masked.
        """
        if running_unit_tests() and not self.allow_in_tests:
            super().log_not_sent(subject, to)
            return
        logged_recipients = ", ".join(masked_recipients(to))
        logger.error(
            SmarterFormattedText.banner(
                f"[EMAIL NOT SENT] SMTP is not configured, so '{subject}' was not sent to: {logged_recipients}",
                "To send email, add your SMTP server's credentials to .env, and restart the platform:",
                "",
                "    SMARTER_SUBSYSTEM_SMTP_USERNAME=<your SMTP username>",
                "    SMARTER_SUBSYSTEM_SMTP_PASSWORD=<your SMTP password>",
                "    SMARTER_SUBSYSTEM_SMTP_HOST=<your SMTP server>  # not needed for AWS SES when AWS_REGION is set",
                "    SMARTER_SUBSYSTEM_SMTP_PORT=587                 # optional",
                "",
                "With AWS Simple Email Service, create SMTP credentials in the SES console:",
                "https://docs.aws.amazon.com/ses/latest/dg/smtp-credentials.html",
            )
        )

    def _deliver(self, message: MIMEMultipart, recipients: list[str], bcc: list[str]) -> None:
        """
        Deliver a message with SMTP, over TLS if ``smarter_settings.subsystem_smtp_use_tls`` is True.

        :param message: The message.
        :param recipients: The addresses in the ``To`` header.
        :param bcc: The addresses of the blind copy, which are added only to the envelope.
        :raises EmailServiceError: If the sender, the server or the credentials are not configured.
        :raises smtplib.SMTPException: If the server refuses the credentials or the message.
        """
        if not smarter_settings.subsystem_smtp_from_email:
            raise EmailServiceError("smtp_from_email is not configured")
        if smarter_settings.subsystem_smtp_host is None or smarter_settings.subsystem_smtp_port is None:
            raise EmailServiceError("SMTP host or port is not configured")
        if smarter_settings.subsystem_smtp_username is None or smarter_settings.subsystem_smtp_password is None:
            raise EmailServiceError("SMTP username or password is not configured")
        with self.smtp_class(smarter_settings.subsystem_smtp_host, smarter_settings.subsystem_smtp_port) as server:
            if smarter_settings.subsystem_smtp_use_tls:
                server.starttls()
            server.login(
                smarter_settings.subsystem_smtp_username.get_secret_value(),
                smarter_settings.subsystem_smtp_password.get_secret_value(),
            )
            # the envelope's recipients include the blind copies, which the message's headers do not.
            server.sendmail(message["From"], recipients + bcc, message.as_string())


@dataclass
class SentEmail:
    """
    An email that :class:`InMemoryEmailService` accepted, recorded so that a test can inspect it.

    ``InMemoryEmailService._deliver()`` creates one from each message, and appends it to
    :attr:`InMemoryEmailService.outbox`. Nothing was really sent.

    **Fields**

    - ``recipients`` and ``bcc``: the addresses in the ``To`` header, and those of the blind copy, which the message
      itself does not contain.
    - ``body``: the text or HTML of the message's first part. Text that is not ASCII appears as it is encoded in the
      message.
    - ``headers``: all the headers of the message, including the subject and the sender.
    - ``attachments``: the files, decoded to their original bytes.
    """

    subject: str
    sender: str
    recipients: list[str]
    bcc: list[str] = field(default_factory=list)
    body: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    attachments: list[EmailAttachment] = field(default_factory=list)


class InMemoryEmailService(EmailService):
    """
    An email service that keeps each message in :attr:`outbox` instead of sending it, for tests and local development.

    A test installs the service with :func:`configure_email`, runs the code that sends email, and inspects the outbox:

    .. code-block:: python

        email = InMemoryEmailService()
        configure_email(lambda: email)
        infrastructure.email.send_email(subject="Welcome!", body="Hello", to="user@example.com")
        email.outbox[0].recipients  # ["user@example.com"]
        configure_email(None)

    Set :attr:`fail` to an error message to test a delivery that fails.

    :param ready: Whether the service is ready. Pass False to test a platform without email.
    """

    def __init__(self, ready: bool = True, **kwargs):
        super().__init__(provider_name="memory", **kwargs)
        self._ready = ready
        self.outbox: list[SentEmail] = []
        self.fail: Optional[str] = None
        """Set to make delivery fail with this error."""

    @property
    def ready(self) -> bool:
        """Whether the service is ready, as set in the constructor."""
        return self._ready

    def _deliver(self, message: MIMEMultipart, recipients: list[str], bcc: list[str]) -> None:
        """
        Append a message to :attr:`outbox`, as a :class:`SentEmail`.

        :param message: The message.
        :param recipients: The addresses in the ``To`` header.
        :param bcc: The addresses of the blind copy.
        :raises EmailServiceError: If :attr:`fail` is set.
        """
        if self.fail:
            raise EmailServiceError(self.fail)
        payload = message.get_payload()
        # A multipart message's payload is its parts, of which the first is the body.
        body = str(payload)
        if isinstance(payload, list) and payload:
            first_part = payload[0]
            if isinstance(first_part, Message):
                body = str(first_part.get_payload())
        attachments: list[EmailAttachment] = []
        for part in message.walk():
            if part.get_content_disposition() != "attachment":
                continue
            # decode=True returns the attachment's bytes, or None for a part that has no payload.
            content = part.get_payload(decode=True)
            if not isinstance(content, bytes):
                content = b""
            attachment = EmailAttachment(
                filename=str(part.get_filename()),
                content=content,
                content_type=part.get_content_type(),
            )
            attachments.append(attachment)
        self.outbox.append(
            SentEmail(
                subject=str(message["Subject"]),
                sender=str(message["From"]),
                recipients=list(recipients),
                bcc=list(bcc),
                body=str(body),
                headers={key: str(value) for key, value in message.items()},
                attachments=attachments,
            )
        )


_email_factory: Optional[Callable[[], EmailService]] = None
_email: Optional[EmailService] = None


def configure_email(factory: Optional[Callable[[], EmailService]]) -> None:
    """
    Set the factory of the email service that :func:`get_email` returns, and discard the current service.

    :param factory: A function that returns the service, or None to restore the default, :func:`default_email_service`.
    """
    global _email_factory, _email  # pylint: disable=global-statement
    _email_factory = factory
    _email = None


def default_email_service() -> EmailService:
    """
    Create the email service that ``smarter_settings.subsystem_email_backend`` selects.

    :returns: A :class:`~smarter.apps.core.infrastructure.providers.aws.email.SESEmailService` for ``ses``, or a
        :class:`SMTPEmailService` for ``smtp``.
    """
    if smarter_settings.subsystem_email_backend == "ses":
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.infrastructure.providers.aws.email import SESEmailService

        return SESEmailService()
    return SMTPEmailService()


def get_email() -> EmailService:
    """
    Return the email service, which is created at the first call.

    :returns: The service of the factory that :func:`configure_email` set, or that of :func:`default_email_service`.
    """
    global _email  # pylint: disable=global-statement
    if _email is None:
        _email = _email_factory() if _email_factory is not None else default_email_service()
    return _email


__all__ = [
    "EmailAttachment",
    "EmailService",
    "InMemoryEmailService",
    "SMTPEmailService",
    "SentEmail",
    "configure_email",
    "default_email_service",
    "get_email",
    "masked_recipients",
]
