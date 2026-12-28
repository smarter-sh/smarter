"""
The checks of a Provider, and their results.

- :class:`ProviderVerificationTypes` lists the checks, e.g. that the Provider's api answers.
- :class:`ProviderVerification` is the result of one check of one Provider.

The functions that run the checks are in :mod:`smarter.apps.backoffice.provider.verification.provider`.
"""

import datetime
from typing import Optional

from django.db import models

from smarter.apps.backoffice.provider.const import (
    VERIFICATION_LEAD_TIME,
    VERIFICATION_LIFETIME,
)
from smarter.lib.django.models import TimestampedModel

from .provider import Provider


class ProviderVerificationTypes(models.TextChoices):
    """
    The checks that a Provider's verification consists of.

    Each is one function of :mod:`smarter.apps.backoffice.provider.verification.provider`, and its result is one
    :class:`ProviderVerification` row.
    """

    API_CONNECTIVITY = "api_connectivity", "Api Connectivity"
    """The API answers a request that is authenticated with the Provider's API key."""

    LOGO = "logo", "Logo"
    """The Provider has a logo, which is a PNG, JPEG or SVG file."""

    CONTACT_EMAIL = "contact_email", "Contact Email"
    """The Provider has a contact email address, which has been verified."""

    SUPPORT_EMAIL = "support_email", "Support Email"
    """The Provider has a support email address, which has been verified."""

    WEBSITE_URL = "website_url", "Website URL"
    """The website url returns an HTML page."""

    TOS_URL = "tos_url", "Terms of Service URL"
    """The terms of service url returns an HTML page that contains "Terms of Service"."""

    DOCS_URL = "docs_url", "Documentation URL"
    """The documentation url returns an HTML page that contains "Documentation"."""

    PRIVACY_POLICY_URL = "privacy_policy_url", "Privacy Policy URL"
    """The privacy policy url returns an HTML page that contains "Privacy Policy"."""

    TOS_ACCEPTANCE = "tos_acceptance", "Terms of Service Acceptance"
    """A user accepted the vendor's terms of service, on a recorded date."""

    PRODUCTION_API_KEY = "production_api_key", "Production API Key"
    """The Provider has an API key, in the environment or in its Secret: see :meth:`Provider.resolve_api_key`."""


class ProviderVerification(TimestampedModel):
    """
    One check of a Provider, of one :class:`ProviderVerificationTypes`, and its result.

    E.g. that its api answers, or that its terms of service url works. A failed check keeps its error message.
    """

    class Meta:
        verbose_name = "Provider Verification"
        verbose_name_plural = "Provider Verifications"
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "verification_type"], name="provider_providerverification_unique"
            ),
        ]

    provider = models.ForeignKey(Provider, on_delete=models.CASCADE, blank=False, null=False)
    verification_type = models.CharField(
        max_length=32,
        choices=ProviderVerificationTypes,
        default=ProviderVerificationTypes.API_CONNECTIVITY,
        blank=False,
        null=False,
    )
    is_successful = models.BooleanField(default=False, blank=False, null=False)
    error_message = models.TextField(blank=True, null=True)

    @property
    def is_valid(self) -> bool:
        """
        Return whether the check succeeded less than ``VERIFICATION_LIFETIME`` seconds ago.

        A check with a valid result need not run again. A verification saved within the last second has an
        ``elapsed_updated`` of 0, which is valid.

        :returns: True if the result still holds. A failed check, or a row that has not been saved, is never valid.
        """
        if self.elapsed_updated is None:
            return False
        return self.is_successful and self.elapsed_updated < VERIFICATION_LIFETIME

    @property
    def next_verification(self) -> Optional[datetime.datetime]:
        """
        Return when the check is due again: ``VERIFICATION_LEAD_TIME`` seconds before its result expires.

        :returns: The time, or None for a verification that has not been saved yet.
        """
        if self.updated_at is None:
            return None
        return self.updated_at + datetime.timedelta(seconds=VERIFICATION_LIFETIME - VERIFICATION_LEAD_TIME)

    def __str__(self) -> str:
        """String representation of the verification."""
        return f"{self.provider.name} - {self.verification_type}: {'Success' if self.is_successful else 'Failed'}"


__all__ = ["ProviderVerification", "ProviderVerificationTypes"]
