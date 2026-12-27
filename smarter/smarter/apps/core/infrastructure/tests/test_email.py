"""
Test :mod:`smarter.apps.core.infrastructure.services.email`.

No email is sent: SMTP is a fake SMTP class, and the other tests use the in-memory email service.
"""

import smtplib
from unittest.mock import MagicMock, patch

from pydantic import SecretStr

from smarter.apps.core.infrastructure import receivers
from smarter.apps.core.infrastructure.providers.aws.email import SESEmailService
from smarter.apps.core.infrastructure.services import (
    EmailAttachment,
    InMemoryEmailService,
    SMTPEmailService,
    configure_email,
    get_email,
    infrastructure,
)
from smarter.apps.core.infrastructure.services.email import (
    EmailService,
    default_email_service,
    masked_recipients,
)
from smarter.apps.core.infrastructure.signals import email_failed, email_sent
from smarter.lib.unittest.log_capture import WrappedLoggerCapture

from .base import InfrastructureTestBase

MODULE = "smarter.apps.core.infrastructure.services.email"


def smtp_settings(**overrides) -> MagicMock:
    """
    Return fake settings for the ``smtp`` backend, completely configured.

    :param overrides: The settings to change, by name.
    :returns: The settings.
    """
    settings = MagicMock(
        smtp_is_configured=True,
        subsystem_smtp_from_email="smarter@example.com",
        subsystem_smtp_host="smtp.example.com",
        subsystem_smtp_port=587,
        subsystem_smtp_use_tls=True,
        subsystem_smtp_username=SecretStr("user"),
        subsystem_smtp_password=SecretStr("password"),
        platform_email_admin="admin@example.com",
    )
    for key, value in overrides.items():
        setattr(settings, key, value)
    return settings


class TestValidateMailList(InfrastructureTestBase):
    """
    Test how the recipients of an email are validated.

    Invalid addresses are removed, and the result is None if none remain. A removed address is logged, but masked,
    because a mistyped address can still identify a person.
    """

    def test_valid_and_invalid(self):
        self.assertEqual(EmailService.validate_mail_list("a@example.com"), ["a@example.com"])
        self.assertEqual(EmailService.validate_mail_list(["a@example.com", "bad"]), ["a@example.com"])
        self.assertIsNone(EmailService.validate_mail_list(["bad"]))
        self.assertIsNone(EmailService.validate_mail_list(["bad"], quiet=True))
        self.assertIsNone(EmailService.validate_mail_list(42))  # type: ignore[arg-type]

    def test_invalid_addresses_are_logged_masked(self):
        with patch(f"{MODULE}.logger") as logger:
            EmailService.validate_mail_list(["a@example.com", "jane.doe@"])
        logged = str(logger.warning.call_args_list)
        self.assertIn("j****@", logged)
        self.assertNotIn("jane.doe", logged)


class TestMaskedRecipients(InfrastructureTestBase):
    """
    Test the function that masks email addresses for the log.

    An address keeps its first letter and its domain, e.g. ``j****@example.com``, which is enough to investigate a
    problem without revealing the person. The function accepts one address, a collection of them, or None.
    """

    def test_masked_recipients(self):
        self.assertEqual(masked_recipients("jane@example.com"), ["j****@example.com"])
        self.assertEqual(
            masked_recipients(["jane@example.com", "bob@example.org"]),
            ["j****@example.com", "b****@example.org"],
        )
        self.assertEqual(masked_recipients({"jane@example.com"}), ["j****@example.com"])
        self.assertEqual(masked_recipients(None), [])
        self.assertEqual(masked_recipients([]), [])


class TestInMemoryEmailService(InfrastructureTestBase):
    """
    Test the behavior that all email services share, with the one that keeps its messages in memory.

    Email never breaks its caller: an email that cannot be sent returns False, and a signal reports the error. Only a
    request to exit the process is raised. The log contains only masked addresses. The tests examine the messages in the
    service's ``outbox``, and set its ``fail`` attribute to simulate a failed delivery.
    """

    def setUp(self):
        super().setUp()
        self.email = InMemoryEmailService()

    def test_send_email(self):
        events = self.capture(email_sent)
        self.assertTrue(self.email.send_email("Hello", "<p>Hi</p>", ["a@example.com", "bad"], html=True))
        self.assertEqual(len(self.email.outbox), 1)
        sent = self.email.outbox[0]
        self.assertEqual((sent.subject, sent.recipients), ("Hello", ["a@example.com"]))
        self.assertIn("Hi", sent.body)
        self.assertEqual(self.sent(events, email_sent)[0]["recipients"], ["a@example.com"])

    def test_sent_email_is_logged_masked(self):
        """The recipients are masked in the log, but complete in the ``email_sent`` signal."""
        events = self.capture(email_sent)
        logs = WrappedLoggerCapture(self, receivers.logger)
        self.assertTrue(self.email.send_email("Hello", "Hi", "jane@example.com"))
        logged = logs.text()
        self.assertIn("j****@example.com", logged)
        self.assertNotIn("jane@example.com", logged)
        self.assertEqual(self.sent(events, email_sent)[0]["recipients"], ["jane@example.com"])

    def test_failed_email_is_logged_masked(self):
        self.email.fail = "mailbox full"
        logs = WrappedLoggerCapture(self, receivers.logger)
        self.assertFalse(self.email.send_email("Hello", "Hi", "jane@example.com", from_email="sender@example.com"))
        logged = logs.text()
        self.assertIn("j****@example.com", logged)
        self.assertNotIn("jane@example.com", logged)
        # the sender's address isn't logged either (#973)
        self.assertNotIn("sender@example.com", logged)

    def test_quiet_and_not_ready_are_logged_masked(self):
        with patch(f"{MODULE}.logger") as logger:
            self.email.send_email("Hello", "Hi", "jane@example.com", quiet=True)
            InMemoryEmailService(ready=False).send_email("Hello", "Hi", "jane@example.com")
        logged = str(logger.debug.call_args_list) + str(logger.warning.call_args_list)
        self.assertIn("j****@example.com", logged)
        self.assertNotIn("jane@example.com", logged)

    def test_attachments(self):
        attachments = [
            EmailAttachment(filename="job.txt", content=b"line 1\n"),
            EmailAttachment(filename="data.gz", content=b"\x1f\x8b", content_type="application/gzip"),
        ]
        self.assertTrue(
            self.email.send_email("Log", "<p>Attached</p>", "a@example.com", html=True, attachments=attachments)
        )
        sent = self.email.outbox[0]
        self.assertIn("Attached", sent.body)
        self.assertEqual(sent.attachments, attachments)
        self.assertIn("multipart/mixed", sent.headers["Content-Type"])

    def test_without_attachments(self):
        self.email.send_email("Hello", "Hi", "a@example.com")
        self.assertEqual(self.email.outbox[0].attachments, [])
        self.assertIn("multipart/alternative", self.email.outbox[0].headers["Content-Type"])

    def test_headers(self):
        """Additional headers, e.g. ``List-Unsubscribe``, are added to the message."""
        headers = {
            "List-Unsubscribe": "<https://example.com/u/>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        }
        self.email.send_email("Hello", "Hi", "a@example.com", headers=headers)
        sent_headers = self.email.outbox[0].headers
        for name, value in headers.items():
            self.assertEqual(sent_headers[name], value)

    def test_attachment_without_subtype(self):
        part = EmailAttachment(filename="blob", content=b"x", content_type="application").mime_part()
        self.assertEqual(part.get_content_type(), "application/octet-stream")
        self.assertIn('filename="blob"', part["Content-Disposition"])

    def test_from_email(self):
        self.email.send_email("Hello", "Hi", "a@example.com", from_email="support@example.com")
        self.assertEqual(self.email.outbox[0].sender, "support@example.com")

    def test_quiet_sends_nothing(self):
        self.assertFalse(self.email.send_email("Hello", "Hi", "a@example.com", quiet=True))
        self.assertEqual(self.email.outbox, [])

    def test_no_valid_recipient(self):
        self.assertFalse(self.email.send_email("Hello", "Hi", ["bad"]))
        self.assertEqual(self.email.outbox, [])

    def test_not_ready(self):
        email = InMemoryEmailService(ready=False)
        self.assertFalse(email.send_email("Hello", "Hi", "a@example.com"))
        self.assertFalse(email.send_email("Hello", "Hi", "a@example.com", quiet=True))
        self.assertEqual(email.outbox, [])

    def test_failure_is_not_raised(self):
        """A failed delivery is reported by a signal, and is not raised."""
        events = self.capture(email_failed)
        self.email.fail = "mailbox full"
        self.assertFalse(self.email.send_email("Hello", "Hi", "a@example.com"))
        self.assertIn("mailbox full", self.sent(events, email_failed)[0]["error"])

    def test_system_exit_is_raised(self):
        with patch.object(self.email, "_deliver", side_effect=SystemExit):
            with self.assertRaises(SystemExit):
                self.email.send_email("Hello", "Hi", "a@example.com")


class TestSMTPEmailService(InfrastructureTestBase):
    """
    Test the delivery of email with an SMTP server.

    The service encrypts the connection if TLS is configured, logs in, and sends the message to each recipient. The
    admin's blind copy is an additional recipient that does not appear in the message. Without a complete configuration
    nothing is sent, and the log explains how to configure it. ``setUp()`` replaces the SMTP class with a mock, whose
    connection is ``self.server``, and each test patches the settings.
    """

    def setUp(self):
        super().setUp()
        self.smtp_class = MagicMock(spec=smtplib.SMTP)
        self.server = self.smtp_class.return_value.__enter__.return_value
        self.email = SMTPEmailService(allow_in_tests=True, smtp_class=self.smtp_class)

    def test_send_email(self):
        with patch(f"{MODULE}.smarter_settings", smtp_settings()):
            self.assertTrue(self.email.send_email("Hello", "Hi", ["a@example.com", "b@example.com"]))
        self.smtp_class.assert_called_once_with("smtp.example.com", 587)
        self.server.starttls.assert_called_once()
        self.server.login.assert_called_once_with("user", "password")
        sender, recipients, message = self.server.sendmail.call_args.args
        self.assertEqual(sender, "smarter@example.com")
        # each recipient is a recipient, rather than one comma-separated string, and the admin's
        # blind copy is on the envelope, but not in the message, where the recipients would see it.
        self.assertEqual(recipients, ["a@example.com", "b@example.com", "admin@example.com"])
        self.assertIn("Subject: Hello", message)
        self.assertNotIn("Bcc", message)
        self.assertNotIn("admin@example.com", message)

    def test_attachment(self):
        attachment = EmailAttachment(filename="job.txt", content=b"the whole log")
        with patch(f"{MODULE}.smarter_settings", smtp_settings()):
            self.assertTrue(self.email.send_email("Log", "Attached", "a@example.com", attachments=[attachment]))
        message = self.server.sendmail.call_args.args[2]
        self.assertIn('Content-Disposition: attachment; filename="job.txt"', message)
        self.assertIn("dGhlIHdob2xlIGxvZw==", message)  # base64 of the log

    def test_without_admin_bcc(self):
        """An email that contains a secret, e.g. a password reset link, has no blind copy."""
        with patch(f"{MODULE}.smarter_settings", smtp_settings()):
            self.assertTrue(self.email.send_email("Reset", "secret link", "a@example.com", bcc_admin=False))
        self.assertEqual(self.server.sendmail.call_args.args[1], ["a@example.com"])

    def test_without_tls(self):
        with patch(
            f"{MODULE}.smarter_settings", smtp_settings(subsystem_smtp_use_tls=False, platform_email_admin=None)
        ):
            self.assertTrue(self.email.send_email("Hello", "Hi", "a@example.com"))
        self.server.starttls.assert_not_called()

    def test_smtp_error(self):
        self.server.sendmail.side_effect = smtplib.SMTPRecipientsRefused({})
        with patch(f"{MODULE}.smarter_settings", smtp_settings()):
            self.assertFalse(self.email.send_email("Hello", "Hi", "a@example.com"))

    def test_incomplete_configuration(self):
        for overrides in (
            {"subsystem_smtp_from_email": None},
            {"subsystem_smtp_host": None},
            {"subsystem_smtp_password": None},
        ):
            with self.subTest(**overrides), patch(f"{MODULE}.smarter_settings", smtp_settings(**overrides)):
                self.assertFalse(self.email.send_email("Hello", "Hi", "a@example.com"))
        self.server.sendmail.assert_not_called()

    def test_not_configured(self):
        with patch(f"{MODULE}.smarter_settings", smtp_settings(smtp_is_configured=False)):
            self.assertFalse(self.email.ready)
            self.assertFalse(self.email.send_email("Hello", "Hi", "a@example.com"))
        self.smtp_class.assert_not_called()

    def test_not_configured_logs_instructions(self):
        """Without an SMTP configuration, each email that is not sent logs how to configure it, unless it is quiet."""
        with (
            patch(f"{MODULE}.smarter_settings", smtp_settings(smtp_is_configured=False)),
            patch(f"{MODULE}.logger") as logger,
        ):
            self.email.send_email("Welcome", "Hi", "a@example.com")
            self.email.send_email("Welcome", "Hi", "a@example.com")
            self.email.send_email("Quiet", "Hi", "a@example.com", quiet=True)
        self.assertEqual(logger.error.call_count, 2)
        banner = logger.error.call_args.args[0]
        # the recipient is masked: the banner is written to the logs.
        self.assertIn("'Welcome' was not sent to: a****@example.com", banner)
        self.assertNotIn("a@example.com", banner)
        self.assertIn("SMARTER_SUBSYSTEM_SMTP_USERNAME", banner)
        self.assertIn("SMARTER_SUBSYSTEM_SMTP_PASSWORD", banner)

    def test_nothing_is_sent_from_unit_tests(self):
        """By default, SMTP is not ready in the unit tests, so that no test sends email to a real person."""
        email = SMTPEmailService(smtp_class=self.smtp_class)
        with patch(f"{MODULE}.smarter_settings", smtp_settings()):
            self.assertFalse(email.ready)
            self.assertFalse(email.send_email("Hello", "Hi", "a@example.com"))
        self.smtp_class.assert_not_called()

    def test_unit_tests_log_one_line(self):
        """In the unit tests, an email that is not sent logs one warning, instead of the instructions."""
        email = SMTPEmailService(smtp_class=self.smtp_class)
        with patch(f"{MODULE}.smarter_settings", smtp_settings()), patch(f"{MODULE}.logger") as logger:
            email.send_email("Hello", "Hi", "a@example.com")
        logger.error.assert_not_called()
        logger.warning.assert_called_once()


class TestDefaultEmailService(InfrastructureTestBase):
    """
    Test that the operator's setting selects how email is delivered.

    ``smarter_settings.subsystem_email_backend`` is ``smtp`` for an SMTP server, or ``ses`` for the API of AWS Simple
    Email Service. The settings are patched.
    """

    def test_smtp(self):
        with patch(f"{MODULE}.smarter_settings", smtp_settings(subsystem_email_backend="smtp")):
            self.assertIsInstance(default_email_service(), SMTPEmailService)

    def test_ses(self):
        with patch(f"{MODULE}.smarter_settings", smtp_settings(subsystem_email_backend="ses")):
            self.assertIsInstance(default_email_service(), SESEmailService)
            configure_email(None)
            self.assertIsInstance(get_email(), SESEmailService)


class TestAdminBcc(InfrastructureTestBase):
    """
    Test the blind copy with which the platform's admin receives the email that the platform sends.

    The admin gets no second copy of an email that is already addressed to them, and no copy of one that contains a
    secret. An admin address that is missing or invalid is ignored. The settings are patched.
    """

    def test_admin_bcc(self):
        for email_admin, recipients, expected in (
            ("admin@example.com", ["a@example.com"], ["admin@example.com"]),
            ("Admin@Example.com", ["admin@example.com"], []),
            (None, ["a@example.com"], []),
            ("not an email", ["a@example.com"], []),
        ):
            with (
                self.subTest(email_admin=email_admin),
                patch(f"{MODULE}.smarter_settings", smtp_settings(platform_email_admin=email_admin)),
            ):
                self.assertEqual(EmailService.admin_bcc(recipients), expected)

    def test_in_memory_bcc(self):
        email = InMemoryEmailService()
        with patch(f"{MODULE}.smarter_settings", smtp_settings()):
            email.send_email("Hello", "Hi", "a@example.com")
            email.send_email("Reset", "secret", "a@example.com", bcc_admin=False)
        self.assertEqual([sent.bcc for sent in email.outbox], [["admin@example.com"], []])
        self.assertNotIn("Bcc", email.outbox[0].headers)


class TestConfigureEmail(InfrastructureTestBase):
    """
    Test that a test can replace the platform's email service, and restore it.

    By default the service uses SMTP, and is created once. ``configure_email()`` installs another one, which the rest of
    the platform then uses through ``infrastructure.email``, and ``configure_email(None)`` restores the default.
    """

    def test_default_and_configured(self):
        self.assertIsInstance(get_email(), SMTPEmailService)
        self.assertIs(get_email(), get_email())
        fake = InMemoryEmailService()
        configure_email(lambda: fake)
        self.assertIs(get_email(), fake)
        self.assertIs(infrastructure.email, fake)
        configure_email(None)
        self.assertIsInstance(get_email(), SMTPEmailService)
