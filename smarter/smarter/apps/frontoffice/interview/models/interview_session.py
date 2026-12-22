"""
InterviewSession model.

- :class:`InterviewSession`: one person's run through an Interview, in a chat session.
"""

from django.db import models

from smarter.lib.django.models import TimestampedModel

from .interview import Interview


class InterviewSession(TimestampedModel):
    """
    One run through an Interview, in a chat session of the LLMClient that holds it.

    ``created_at`` is when it started. The answers are the session's
    :class:`~smarter.apps.backoffice.prompt.models.ContentChoice` rows whose ``interview_session`` is this one, each with its
    :class:`~smarter.apps.backoffice.prompt.models.ContentChoiceAnswer`.
    """

    class Statuses(models.TextChoices):
        """Where the run is."""

        IN_PROGRESS = "in_progress", "In progress"
        FINISHED = "finished", "Finished"
        TIMED_OUT = "timed_out", "Timed out"

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Interview sessions"

    #: The chat session. A chat session holds an Interview once.
    prompt = models.OneToOneField("prompt.Prompt", on_delete=models.CASCADE, related_name="interview_session")

    interview = models.ForeignKey(Interview, on_delete=models.CASCADE, related_name="sessions")

    #: Which of the person's runs through the Interview this is, from 1.
    attempt = models.PositiveSmallIntegerField(default=1)

    #: The name of the step that waits for its answer, or empty once the run is over.
    current_step = models.CharField(max_length=50, blank=True, default="")

    status = models.CharField(max_length=16, choices=Statuses, default=Statuses.IN_PROGRESS)

    #: When a quiz with a time limit must be finished, or null.
    deadline = models.DateTimeField(null=True, blank=True)

    finished_at = models.DateTimeField(null=True, blank=True)

    #: The points that a quiz's answers earned, and the points of the steps that it asked. Null for a survey.
    score = models.FloatField(null=True, blank=True)
    max_score = models.FloatField(null=True, blank=True)

    #: Whether a finished quiz was passed. Null for a survey, and for a quiz in progress.
    passed = models.BooleanField(null=True, blank=True)

    #: The run's record, once it is over: the answers by step, and what the mode adds, e.g. an order's lines and
    #: total, a triage's outcome and route, an attestation's signature, a checklist's failures, and what the submit
    #: tool answered. An attestation's record is never changed.
    result = models.JSONField(null=True, blank=True)

    #: An order's cart, which its cart step fills: :class:`~smarter.apps.frontoffice.catalog.cart.Cart` as JSON, whose prices are
    #: decimal strings. Null until the person reaches the cart step.
    cart = models.JSONField(null=True, blank=True)

    #: The typed values of the run's fields, by step name, beside the person's own words, which the answer keeps: a
    #: field whose format is address has :class:`~smarter.apps.frontoffice.interview.formats.addresses.InterviewAddress` as JSON, and one
    #: whose format is datetime has the moment as ISO 8601 with its offset from UTC. The record gives each one as
    #: its answer's ``value``. Under ``smarter.suggestions``, which no step can be named, it keeps the suggestions of
    #: a field's validator that wait for the person's pick, by step name.
    values = models.JSONField(default=dict, blank=True)

    #: An order's quote, from its Interview's ``quote.tool``: :class:`~smarter.apps.frontoffice.interview.modes.quotes.InterviewQuote`
    #: as JSON, whose amounts are decimal strings. Null until the order is confirmed, and again when the person changes it.
    quote = models.JSONField(null=True, blank=True)

    #: When the submit tool accepted the record, or null.
    submitted_at = models.DateTimeField(null=True, blank=True)

    @property
    def is_over(self) -> bool:
        """Whether the run is finished or timed out."""
        return self.status != self.Statuses.IN_PROGRESS

    def __str__(self) -> str:
        return f"{self.interview} - {self.prompt_id} - {self.status}"  # type: ignore[attr-defined]


__all__ = ["InterviewSession"]
