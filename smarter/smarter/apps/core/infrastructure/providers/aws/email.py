"""
Email on AWS, with Simple Email Service (SES): the alternative to an SMTP server.

An SMTP server requires a password, which must be stored and replaced, and a network port of its own. SES accepts email
through an ordinary HTTPS request that is authenticated with the IAM role of the pod. The platform's pods then hold no
email password, and can reach SES in the same way as the rest of AWS, through the egress proxy (ADR-038, decision 2,
issue #1085).

The operator selects it with ``SMARTER_SUBSYSTEM_EMAIL_BACKEND=ses``, and
:func:`~smarter.apps.core.infrastructure.services.email.get_email` then creates :class:`SESEmailService`. The code that
sends email does not change.

**What SES requires**

- The domain of the sender's address, ``SMARTER_SUBSYSTEM_SMTP_FROM_EMAIL``, must be a verified identity in SES.
- The IAM role of each pod that sends email needs the permission ``ses:SendRawEmail``.
- The platform's cloud provider must be ``aws``, which supplies the session (:func:`default_ses_client`).
"""

from email.mime.multipart import MIMEMultipart
from typing import Any, Callable, List, Optional, Union

from botocore.exceptions import BotoCoreError, ClientError

from smarter.apps.core.infrastructure.exceptions import EmailServiceError
from smarter.apps.core.infrastructure.services.email import (
    EmailService,
    masked_recipients,
)
from smarter.common.conf import smarter_settings
from smarter.common.helpers.console_helpers import SmarterFormattedText
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.unittest import running_unit_tests

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.INFRASTRUCTURE_LOGGING])


def default_ses_client() -> Any:
    """
    Create the boto3 client of SES, from the session of the platform's cloud provider.

    :returns: The client, for the region ``smarter_settings.aws_region``.
    :raises EmailServiceError: If the cloud provider is not AWS, or AWS does not accept its credentials.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.core.infrastructure.services import infrastructure

    from .provider import AWSProvider

    provider = infrastructure.provider
    if not isinstance(provider, AWSProvider):
        raise EmailServiceError(f"the ses email backend needs the AWS cloud provider, not {provider.name}")
    if not provider.ready or provider.session is None:
        raise EmailServiceError("AWS is not configured, so SES can't send email")
    client = provider.session.client("ses", region_name=smarter_settings.aws_region)
    return client


class SESEmailService(EmailService):
    """
    The platform's outgoing email, delivered by Amazon.

    The activation of an account, the reset of a password and the monthly report all become an email that SES sends to
    the recipient. The base class, :class:`~smarter.apps.core.infrastructure.services.email.EmailService`, builds the
    message. This class only transfers it.

    :func:`~smarter.apps.core.infrastructure.services.email.get_email` creates the service when
    ``smarter_settings.subsystem_email_backend`` is ``ses``. It is ready when the sender's address and the AWS region
    are configured. A missing permission, or a sender that is not verified, is found only when an email is sent.

    In the unit tests the service is never ready, so that a test cannot email a real person, unless ``allow_in_tests``
    is True.

    :param allow_in_tests: True to send email in the unit tests, normally with a fake client.
    :param client_factory: A function that returns the boto3 client of SES. The default is :func:`default_ses_client`.
    """

    def __init__(
        self, allow_in_tests: bool = False, client_factory: Optional[Callable[[], Any]] = None, **kwargs
    ) -> None:
        super().__init__(provider_name="ses", **kwargs)
        self.allow_in_tests = allow_in_tests
        self.client_factory = client_factory or default_ses_client
        self._client: Any = None

    @property
    def ready(self) -> bool:
        """
        Whether the sender's address and the AWS region are configured.

        SES itself is not contacted.

        The value is always False in the unit tests, unless ``allow_in_tests`` is True.
        """
        if running_unit_tests() and not self.allow_in_tests:
            return False
        return bool(smarter_settings.email_is_configured)

    @property
    def client(self) -> Any:
        """The boto3 client of SES, created when it is first used."""
        if self._client is None:
            self._client = self.client_factory()
        return self._client

    def log_not_sent(self, subject: str, to: Union[str, List[str]]) -> None:
        """
        Log an email that was not sent because SES is not configured, with instructions to configure it.

        In the unit tests, where no email is ever sent, a one-line warning is logged instead. The recipients are masked.

        :param subject: The subject of the email.
        :param to: The recipients.
        """
        if running_unit_tests() and not self.allow_in_tests:
            super().log_not_sent(subject, to)
            return
        logged_recipients = ", ".join(masked_recipients(to))
        logger.error(
            SmarterFormattedText.banner(
                f"[EMAIL NOT SENT] SES is not configured, so '{subject}' was not sent to: {logged_recipients}",
                "The ses email backend needs a From address and an AWS region:",
                "",
                "    SMARTER_SUBSYSTEM_SMTP_FROM_EMAIL=<an address of a verified SES identity>",
                "    AWS_REGION=<the region of the SES identity>",
                "",
                "and ses:SendRawEmail on the pod's IAM role. To use an SMTP server instead, set",
                "SMARTER_SUBSYSTEM_EMAIL_BACKEND=smtp.",
            )
        )

    def _deliver(self, message: MIMEMultipart, recipients: list[str], bcc: list[str]) -> None:
        """
        Send a message with the ``SendRawEmail`` operation of SES.

        :param message: The complete message.
        :param recipients: The addresses in the message's ``To`` header.
        :param bcc: The addresses of the blind copies, which the message itself does not contain.
        :raises EmailServiceError: If no sender is configured, SES refuses the message, or SES cannot be reached. The
            exception contains only the error code of SES, because its explanation can contain addresses.
        """
        if not smarter_settings.subsystem_smtp_from_email:
            raise EmailServiceError("smtp_from_email is not configured")
        try:
            # the destinations include the blind copies, which the message's headers do not.
            response = self.client.send_raw_email(
                Source=message["From"],
                Destinations=recipients + bcc,
                RawMessage={"Data": message.as_bytes()},
            )
        except ClientError as error:
            # only SES's error code: its message can quote the addresses.
            code = error.response.get("Error", {}).get("Code", "ClientError")
            raise EmailServiceError(f"SES refused the email: {code}") from error
        except BotoCoreError as error:
            raise EmailServiceError(f"SES could not be reached: {type(error).__name__}") from error
        message_id = response.get("MessageId", "")
        logger.debug("SES accepted the email, message id %s", message_id)


__all__ = ["SESEmailService", "default_ses_client"]
