"""ContentChoice and ContentChoiceAnswer models for the prompt app."""

from django.db import models

from smarter.apps.frontoffice.llmclient.const import EXPERIMENT_NAME_MAX_LENGTH
from smarter.lib import json
from smarter.lib.django.models import TimestampedModel

from .prompt import Prompt


class ContentChoice(TimestampedModel):
    """
    A question that the LLM or an Interview asked in a chat session, of one of the :class:`Kinds`.

    Its :class:`ContentChoiceAnswer` is the person's answer. A question without one was skipped, or still waits.
    It belongs to the chat session, and so to the session's LLMClient, and names no person.
    """

    class Kinds(models.TextChoices):
        """What the person is asked."""

        PAIR = "pair", "Pair"
        MULTIPLE_CHOICE = "multiple_choice", "Multiple choice"
        RATING = "rating", "Rating"
        TEXT = "text", "Text"
        CONTENT = "content", "Content"
        CHECK = "check", "Check"

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Content choices"
        constraints = [
            models.UniqueConstraint(fields=["prompt", "message_id"], name="prompt_content_choice_unique"),
        ]

    prompt = models.ForeignKey(Prompt, on_delete=models.CASCADE)

    #: The ``smarter_message_id`` of the LLM's message that asked it, in the session's history.
    message_id = models.CharField(max_length=64)

    #: The id of the LLM's tool call that asked it, which the answer answers, or empty for an Interview's step.
    tool_call_id = models.CharField(max_length=255, blank=True, default="")

    kind = models.CharField(max_length=32, choices=Kinds)

    question = models.TextField()

    #: The options, in order: ``[{"title": "...", "content": "..."}]``, and, in a side-by-side comparison of an A/B
    #: test, ``"variant"``, the name of the variant that wrote the answer.
    options = models.JSONField(default=list, encoder=json.SmarterJSONEncoder)

    #: The fewest and the most options that the person may pick. An answer of their own counts as one.
    min_picks = models.PositiveSmallIntegerField(default=1)
    max_picks = models.PositiveSmallIntegerField(default=1)

    #: Whether the person may write an answer of their own.
    allow_other = models.BooleanField(default=False)

    #: The Interview run that asked it, or null for a question of the LLM's.
    interview_session = models.ForeignKey(
        "interview.InterviewSession", on_delete=models.CASCADE, null=True, blank=True, related_name="content_choices"
    )

    #: The name of the Interview's step that it asks, or empty.
    step = models.CharField(max_length=50, blank=True, default="")

    #: The name of the LLMClient's A/B test that asked it, when it is a side-by-side comparison of two answers, or
    #: empty. Each of its options then names the variant that wrote it, in its ``variant`` key.
    experiment = models.CharField(max_length=EXPERIMENT_NAME_MAX_LENGTH, blank=True, default="")

    #: Whether the answer to a quiz's step earned all of its points, and what it earned. Null for anything else.
    correct = models.BooleanField(null=True, blank=True)
    points = models.FloatField(null=True, blank=True)

    @property
    def offers_no_opinion(self) -> bool:
        """
        Whether the person may answer that they have no opinion either way, beside picking one, both or neither.

        Every pair offers it, the LLM's and an A/B test's, except an Interview's, whose steps score the picks.
        """
        if self.kind != self.Kinds.PAIR:
            return False
        return self.interview_session_id is None  # type: ignore[attr-defined]

    def __str__(self) -> str:
        return f"{self.prompt.pk} - {self.message_id} - {self.kind}"


class ContentChoiceAnswer(TimestampedModel):
    """A person's answer to a :class:`ContentChoice`."""

    content_choice = models.OneToOneField(ContentChoice, on_delete=models.CASCADE, related_name="answer")

    #: The numbers of the options that the person picked, from 1: ``[1, 2]`` is both of a pair, and ``[]`` neither.
    picks = models.JSONField(default=list, encoder=json.SmarterJSONEncoder)

    #: The answer that the person wrote themselves, as the LLM read it, or empty.
    other = models.TextField(blank=True, default="")

    #: Whether the person answered a pair that they have no opinion either way, with no picks: see
    #: :attr:`ContentChoice.offers_no_opinion`.
    no_opinion = models.BooleanField(default=False)

    def __str__(self) -> str:
        return f"{self.content_choice} - {self.picks}"


__all__ = ["ContentChoice", "ContentChoiceAnswer"]
