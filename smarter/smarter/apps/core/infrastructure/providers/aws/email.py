"""
Email with AWS Simple Email Service's HTTPS api.

:class:`SESEmailService` implements :class:`~smarter.apps.core.infrastructure.services.email.EmailService`
with SES's ``SendRawEmail``, on port 443, with the pod's own IAM role. It holds no password, and it
reaches SES through the egress proxy like any other AWS call, so the platform's pods need no SMTP port
(ADR-038, decision 2, issue #1085). It is chosen by ``smarter_settings.subsystem_email_backend``
``ses``; see :func:`~smarter.apps.core.infrastructure.services.email.get_email`.

Each pod that sends email needs ``ses:SendRawEmail`` on its IAM role, and the From address's domain
must be a verified SES identity, as for SMTP.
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
    The boto3 SES client, from the AWS provider's session, in ``smarter_settings.aws_region``.

    :returns: The client.
    :raises EmailServiceError: If the platform's cloud provider isn't AWS, or AWS isn't configured.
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
    Email, with AWS Simple Email Service's HTTPS api.

    In the unit tests, nothing is sent, unless ``allow_in_tests`` is True, so that tests never email real
    people.

    :param allow_in_tests: Send email in the unit tests.
    :param client_factory: Returns the boto3 SES client, e.g. a fake. :func:`default_ses_client` by default.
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
        Whether SES is configured: a From address and an AWS region.

        Always False in the unit tests, unless ``allow_in_tests``.
        """
        if running_unit_tests() and not self.allow_in_tests:
            return False
        return bool(smarter_settings.email_is_configured)

    @property
    def client(self) -> Any:
        """The boto3 SES client, created when it is first used."""
        if self._client is None:
            self._client = self.client_factory()
        return self._client

    def log_not_sent(self, subject: str, to: Union[str, List[str]]) -> None:
        """
        Log an email that was not sent, with what SES needs.

        In the unit tests, where email is never sent, a one-line warning is logged instead. The recipients
        are logged masked.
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
