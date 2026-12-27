"""
Test :mod:`smarter.apps.core.infrastructure.providers.aws.email`, which sends email with AWS SES.

No email is sent: SES is a fake boto3 client, and the AWS provider's session is a patched boto3 session.
"""

from unittest.mock import MagicMock, patch

from botocore.exceptions import ClientError, EndpointConnectionError

from smarter.apps.core.infrastructure.exceptions import EmailServiceError
from smarter.apps.core.infrastructure.providers.aws.email import (
    SESEmailService,
    default_ses_client,
)
from smarter.apps.core.infrastructure.providers.memory import InMemoryProvider
from smarter.apps.core.infrastructure.services import EmailAttachment
from smarter.apps.core.infrastructure.signals import email_failed

from .test_aws import AWSTestBase
from .test_email import MODULE as SERVICES_MODULE
from .test_email import smtp_settings

MODULE = "smarter.apps.core.infrastructure.providers.aws.email"


def ses_settings(**overrides) -> MagicMock:
    """
    Return fake settings for the ``ses`` backend: a From address and a region, but no SMTP server.

    :param overrides: The settings to change, by name.
    :returns: The settings.
    """
    settings = smtp_settings(
        subsystem_email_backend="ses",
        subsystem_smtp_host=None,
        subsystem_smtp_password=None,
        email_is_configured=True,
        aws_region="ca-central-1",
    )
    for key, value in overrides.items():
        setattr(settings, key, value)
    return settings


class TestSESEmailService(AWSTestBase):
    """
    Test that email is delivered with the API of AWS Simple Email Service (SES), and how failures are reported.

    The admin's blind copy is a destination of the message, but does not appear in it, where the recipients would see
    it. A refused or undeliverable email returns False instead of raising an exception, and the reported error contains
    no address. ``setUp()`` creates the service with a mock SES client, and patches the settings in both the SES module
    and the email service's module.
    """

    def setUp(self):
        super().setUp()
        self.client = MagicMock()
        self.client.send_raw_email.return_value = {"MessageId": "0100-abc"}
        self.email = SESEmailService(allow_in_tests=True, client_factory=lambda: self.client)
        self.settings = ses_settings()
        for module in (MODULE, SERVICES_MODULE):
            patcher = patch(f"{module}.smarter_settings", self.settings)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_send_email(self):
        self.assertEqual(self.email.provider_name, "ses")
        self.assertTrue(self.email.send_email("Hello", "Hi", ["a@example.com", "b@example.com"]))
        kwargs = self.client.send_raw_email.call_args.kwargs
        self.assertEqual(kwargs["Source"], "smarter@example.com")
        # the admin's blind copy is a destination, but not in the message, where the recipients would see it.
        self.assertEqual(kwargs["Destinations"], ["a@example.com", "b@example.com", "admin@example.com"])
        raw = kwargs["RawMessage"]["Data"]
        self.assertIsInstance(raw, bytes)
        self.assertIn(b"Subject: Hello", raw)
        self.assertNotIn(b"admin@example.com", raw)

    def test_attachment(self):
        attachment = EmailAttachment(filename="job.txt", content=b"the whole log")
        self.assertTrue(self.email.send_email("Log", "Attached", "a@example.com", attachments=[attachment]))
        raw = self.client.send_raw_email.call_args.kwargs["RawMessage"]["Data"]
        self.assertIn(b'Content-Disposition: attachment; filename="job.txt"', raw)

    def test_without_admin_bcc(self):
        """An email that contains a secret, e.g. a password reset link, has no blind copy."""
        self.assertTrue(self.email.send_email("Reset", "secret link", "a@example.com", bcc_admin=False))
        self.assertEqual(self.client.send_raw_email.call_args.kwargs["Destinations"], ["a@example.com"])

    def test_refused(self):
        """
        If SES refuses an email, only the error code is reported, because the message can contain addresses.

        The receiver of the ``email_failed`` signal logs the reported error.
        """
        error = ClientError(
            {"Error": {"Code": "MessageRejected", "Message": "Email address is not verified: a@example.com"}},
            "SendRawEmail",
        )
        self.client.send_raw_email.side_effect = error
        events = self.capture(email_failed)
        self.assertFalse(self.email.send_email("Hello", "Hi", "a@example.com"))
        self.assertEqual(len(events), 1)
        reported = events[0][1]["error"]
        self.assertRegex(reported, "SES refused the email: MessageRejected$")
        self.assertNotIn("a@example.com", reported)

    def test_unreachable(self):
        self.client.send_raw_email.side_effect = EndpointConnectionError(endpoint_url="https://email.example")
        self.assertFalse(self.email.send_email("Hello", "Hi", "a@example.com"))

    def test_without_from_email(self):
        self.settings.subsystem_smtp_from_email = None
        self.assertFalse(self.email.send_email("Hello", "Hi", "a@example.com"))
        self.client.send_raw_email.assert_not_called()

    def test_not_configured(self):
        self.settings.email_is_configured = False
        self.assertFalse(self.email.ready)
        with patch(f"{MODULE}.logger") as logger:
            self.assertFalse(self.email.send_email("Welcome", "Hi", "a@example.com"))
        self.client.send_raw_email.assert_not_called()
        banner = logger.error.call_args.args[0]
        # the recipient is masked: the banner is written to the logs.
        self.assertIn("'Welcome' was not sent to: a****@example.com", banner)
        self.assertNotIn("a@example.com", banner)
        self.assertIn("ses:SendRawEmail", banner)

    def test_nothing_is_sent_from_unit_tests(self):
        """By default, SES is not ready in the unit tests, so that no test sends email to a real person."""
        email = SESEmailService(client_factory=lambda: self.client)
        self.assertFalse(email.ready)
        with patch(f"{MODULE}.logger") as logger, patch(f"{SERVICES_MODULE}.logger"):
            self.assertFalse(email.send_email("Hello", "Hi", "a@example.com"))
        logger.error.assert_not_called()
        self.client.send_raw_email.assert_not_called()

    def test_client_is_created_once(self):
        factory = MagicMock(return_value=self.client)
        email = SESEmailService(allow_in_tests=True, client_factory=factory)
        self.assertIs(email.client, self.client)
        self.assertIs(email.client, self.client)
        factory.assert_called_once_with()


class TestDefaultSESClient(AWSTestBase):
    """
    Test the SES client that the email service creates if it is not given one.

    The client comes from the session of the platform's AWS provider, in the region of the settings, so email uses the
    same credentials as the rest of the platform. An error explains the cause if the platform's provider is not AWS, or
    if AWS is not configured. The session is a mock.
    """

    def test_from_the_aws_provider(self):
        provider = self.aws_provider()
        with (
            patch("smarter.apps.core.infrastructure.services.infrastructure") as infrastructure,
            patch.object(type(provider), "ready", new=True),
            patch(f"{MODULE}.smarter_settings", ses_settings()),
        ):
            infrastructure.provider = provider
            client = default_ses_client()
        session = self.session.return_value
        session.client.assert_called_with("ses", region_name="ca-central-1")
        self.assertIs(client, session.client.return_value)
        self.assertIs(SESEmailService().client_factory, default_ses_client)

    def test_not_aws(self):
        self.assertIsInstance(self.provider, InMemoryProvider)
        with self.assertRaisesRegex(EmailServiceError, "needs the AWS cloud provider"):
            default_ses_client()

    def test_aws_not_ready(self):
        provider = self.aws_provider()
        with (
            patch("smarter.apps.core.infrastructure.services.infrastructure") as infrastructure,
            patch.object(type(provider), "ready", new=False),
        ):
            infrastructure.provider = provider
            with self.assertRaisesRegex(EmailServiceError, "AWS is not configured"):
                default_ses_client()
