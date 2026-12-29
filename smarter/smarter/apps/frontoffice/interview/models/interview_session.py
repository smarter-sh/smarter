"""The InterviewSession model: one person's run through an Interview, in a chat session."""

from typing import TYPE_CHECKING, Optional

from django.db import models

from smarter.lib.django.models import TimestampedModel
from smarter.lib.typing import SmarterDictType

from .interview import Interview

if TYPE_CHECKING:
    from smarter.apps.backoffice.prompt.models import ContentChoice

SESSION_FIELDS = (
    "attempt",
    "current_step",
    "status",
    "deadline",
    "finished_at",
    "score",
    "max_score",
    "passed",
    "result",
    "cart",
    "values",
    "quote",
    "submitted_at",
)
"""The fields of a run that the prompts change, which :meth:`InterviewSession.state` returns."""


class InterviewSession(TimestampedModel):
    """
    One run through an Interview, in a chat session of the LLMClient that holds it.

    ``created_at`` is when it started. The answers are the session's
    :class:`~smarter.apps.backoffice.prompt.models.ContentChoice` rows whose ``interview_session`` is this one, each
    with its :class:`~smarter.apps.backoffice.prompt.models.ContentChoiceAnswer`.
    """

    class Statuses(models.TextChoices):
        """Whether a run is under way, and if not, how it ended."""

        IN_PROGRESS = "in_progress", "In progress"
        """A step waits for its answer."""

        FINISHED = "finished", "Finished"
        """The person answered the last step."""

        TIMED_OUT = "timed_out", "Timed out"
        """A quiz's time limit ran out before the last step."""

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

    #: An order's cart, which its cart step fills: :class:`~smarter.apps.frontoffice.catalog.cart.Cart` as JSON, whose
    #: prices are decimal strings. Null until the person reaches the cart step.
    cart = models.JSONField(null=True, blank=True)

    #: The typed values of the run's fields, by step name, beside the person's own words, which the answer keeps: a
    #: field whose format is address has :class:`~smarter.apps.frontoffice.interview.formats.addresses.InterviewAddress`
    #: as JSON, and one whose format is datetime has the moment as ISO 8601 with its offset from UTC. The record gives
    #: each one as its answer's ``value``. Under ``smarter.suggestions``, which no step can be named, it keeps the
    #: suggestions of a field's validator that wait for the person's pick, by step name.
    values = models.JSONField(default=dict, blank=True)

    #: An order's quote, from its Interview's ``quote.tool``:
    #: :class:`~smarter.apps.frontoffice.interview.modes.quotes.InterviewQuote` as JSON, whose amounts are decimal
    #: strings. Null until the order is confirmed, and again when the person changes it.
    quote = models.JSONField(null=True, blank=True)

    #: When the submit tool accepted the record, or null.
    submitted_at = models.DateTimeField(null=True, blank=True)

    #: The run's questions, oldest first, with their answers, as :meth:`questions` loaded them, plus the ones that this
    #: prompt asked: see :meth:`add_question`. None until :meth:`questions` is first called.
    _questions: Optional[list["ContentChoice"]] = None

    def questions(self) -> list["ContentChoice"]:
        """
        Return the run's questions, oldest first, each with its answer if it has one.

        A prompt reads them from the database once, or from the rows that :meth:`prefetch` fetched with the run, and
        then from memory: the questions that the prompt asks, and their answers, are queued for the worker to save
        (see :mod:`smarter.apps.backoffice.prompt.tasks.content_choices`), so the prompt keeps them here.

        :returns: The questions.
        """
        if self._questions is not None:
            return self._questions
        questions: list["ContentChoice"] = []
        if self.pk is not None:
            prefetched = getattr(self, "_prefetched_objects_cache", {})
            if "content_choices" in prefetched:
                questions = list(prefetched["content_choices"])
            else:
                rows = self.content_choices.select_related("answer").order_by("id")  # type: ignore[attr-defined]
                questions = list(rows)
        self._questions = questions
        return questions

    def add_question(self, question: "ContentChoice") -> None:
        """
        Add a question that this prompt asked, and queued for the worker to save.

        :param question: The question, unsaved.
        """
        questions = self.questions()
        questions.append(question)

    def waiting_question(self) -> Optional["ContentChoice"]:
        """
        Return the newest unanswered question of the step that waits.

        :returns: The question, or None if the step has none.
        """
        found = None
        for question in self.questions():
            if question.step != self.current_step:
                continue
            if getattr(question, "answer", None) is not None:
                continue
            found = question
        return found

    def state(self) -> SmarterDictType:
        """
        Return the fields that the prompts change, as values that Celery can send.

        :returns: Each of :data:`SESSION_FIELDS`, by its name.
        """
        fields: SmarterDictType = {}
        for name in SESSION_FIELDS:
            fields[name] = getattr(self, name)
        return fields

    @classmethod
    def prefetch(cls) -> models.Prefetch:
        """
        Return the prefetch of a run's questions and their answers, for the query that loads the run.

        :returns: The prefetch, which :meth:`questions` then reads.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.prompt.models import ContentChoice

        rows = ContentChoice.objects.select_related("answer").order_by("id")
        return models.Prefetch("content_choices", queryset=rows)

    @property
    def is_over(self) -> bool:
        """Whether the run is finished or timed out."""
        return self.status != self.Statuses.IN_PROGRESS

    def __str__(self) -> str:
        """Return the Interview's name, the id of the chat session, and the run's status, for the Django admin."""
        return f"{self.interview} - {self.prompt_id} - {self.status}"  # type: ignore[attr-defined]


__all__ = ["SESSION_FIELDS", "InterviewSession"]
