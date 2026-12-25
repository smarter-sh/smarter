"""
Interview models.

- :class:`Interview`: a survey or a quiz, configured by an Interview manifest.
"""

from django.db import models

from smarter.apps.core.account.models import MetaDataWithOwnershipModel
from smarter.apps.frontoffice.interview.manifest.models.interview.const import (
    DEFAULT_CURRENCY,
)
from smarter.lib.typing import SmarterDictType


class InterviewMode(models.TextChoices):
    """What an Interview is for.

    See :class:`~smarter.apps.frontoffice.interview.manifest.enum.SAMInterviewMode`.
    """

    SURVEY = "survey", "Survey"
    QUIZ = "quiz", "Quiz"
    ORDER = "order", "Order"
    BOOKING = "booking", "Booking"
    APPLICATION = "application", "Application"
    TRIAGE = "triage", "Triage"
    ATTESTATION = "attestation", "Attestation"
    POLL = "poll", "Poll"
    CHECKLIST = "checklist", "Checklist"


class Interview(MetaDataWithOwnershipModel):
    """
    A survey, a quiz, an order or another of the modes, that an LLMClient holds with a person in its chat.

    The fields are set by the Interview manifest's ``spec``. ``quiz``, ``order``, ``poll``, ``submit``, ``quote`` and ``steps``
    hold the manifest's sections as they were applied, with their manifest names, e.g. ``passingScore`` and ``goTo``, without the fields that were
    left out.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Interviews"
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="interview_interview_unique"),
        ]

    mode = models.CharField(max_length=16, choices=InterviewMode)
    start = models.CharField(
        max_length=50, blank=True, default="", help_text="The name of the first step, or empty for the first one."
    )
    quiz = models.JSONField(
        blank=True,
        null=True,
        help_text=(
            "The rules of a quiz: passingScore, showAnswers, maxAttempts, requireSignIn and timeLimitMinutes. "
            "Null for a survey."
        ),
    )
    order = models.JSONField(
        blank=True, null=True, help_text="The currency of an order, or its Catalog's name. Null for any other mode."
    )
    #: The Catalog that ``order.catalog`` names, which the order's cart step sells from. A Catalog that an Interview
    #: uses can't be deleted.
    catalog = models.ForeignKey(
        "catalog.Catalog",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="interviews",
        help_text="The Catalog that the order's cart sells from. Null for an order without one, and any other mode.",
    )
    poll = models.JSONField(
        blank=True, null=True, help_text="When a poll shows its totals, and whether it is anonymous. Null otherwise."
    )
    submit = models.JSONField(
        blank=True, null=True, help_text="The tool that receives each run's record. Null to only save the record."
    )
    quote = models.JSONField(
        blank=True,
        null=True,
        help_text="The tool that prices an order's fees and taxes. Null for an order without one.",
    )
    steps = models.JSONField(default=list, help_text="The steps, in the order of the manifest.")

    @property
    def quiz_settings(self) -> SmarterDictType:
        """The rules of a quiz, from ``quiz``: an empty dict for a survey."""
        return self.quiz if isinstance(self.quiz, dict) else {}

    @property
    def order_settings(self) -> SmarterDictType:
        """The currency of an order, from ``order``: an empty dict for any other mode."""
        return self.order if isinstance(self.order, dict) else {}

    @property
    def currency(self) -> str:
        """The ISO 4217 code of an order's prices: its Catalog's currency, else ``order.currency``, else the default."""
        if self.catalog is not None:
            return self.catalog.currency
        currency = self.order_settings.get("currency") or DEFAULT_CURRENCY
        return str(currency)

    @property
    def poll_settings(self) -> SmarterDictType:
        """When a poll shows its totals, from ``poll``: an empty dict for any other mode."""
        return self.poll if isinstance(self.poll, dict) else {}

    @property
    def submit_tool(self) -> str:
        """The name of the tool that receives each run's record, or empty."""
        if not isinstance(self.submit, dict):
            return ""
        tool = self.submit.get("tool") or ""
        return str(tool)

    @property
    def quote_tool(self) -> str:
        """The name of the tool that prices an order's fees and taxes, or empty."""
        if not isinstance(self.quote, dict):
            return ""
        tool = self.quote.get("tool") or ""
        return str(tool)


__all__ = ["Interview", "InterviewMode"]
