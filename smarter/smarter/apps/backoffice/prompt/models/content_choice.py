"""
The :class:`ContentChoice` and :class:`ContentChoiceAnswer` models: a question of a chat session, and its answer.

The rows are written by the tasks in :mod:`smarter.apps.backoffice.prompt.tasks.content_choices`. The tools with which
the LLM asks are in :mod:`smarter.apps.backoffice.prompt.content_choices`.
"""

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
        """The kind of question, which decides what the chat displays and what an answer may contain."""

        PAIR = "pair", "Pair"
        """Two options side by side, of which the person picks one, both or neither."""

        MULTIPLE_CHOICE = "multiple_choice", "Multiple choice"
        """A list of options, of which the person picks from ``min_picks`` to ``max_picks``."""

        RATING = "rating", "Rating"
        """A rating, which an Interview's step asks for."""

        TEXT = "text", "Text"
        """An Interview's step that the person answers in their own words."""

        CONTENT = "content", "Content"
        """Content that an Interview's step shows, which the person reads and continues from."""

        CHECK = "check", "Check"
        """A check of an Interview, whose options are pass, fail and "doesn't apply"."""

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Content choices"
        constraints = [
            models.UniqueConstraint(fields=["prompt", "message_id"], name="prompt_content_choice_unique"),
        ]

    prompt = models.ForeignKey(Prompt, on_delete=models.CASCADE)
    """The chat session."""

    message_id = models.CharField(max_length=64)
    """The ``smarter_message_id`` of the LLM's message that asked it, in the session's history."""

    tool_call_id = models.CharField(max_length=255, blank=True, default="")
    """The id of the LLM's tool call that asked it, which the answer answers, or empty for an Interview's step."""

    kind = models.CharField(max_length=32, choices=Kinds)
    """The kind of question: see :class:`Kinds`."""

    question = models.TextField()
    """The question, as the person reads it."""

    options = models.JSONField(default=list, encoder=json.SmarterJSONEncoder)
    """
    The options, in order: ``[{"title": "...", "content": "..."}]``.

    In a side-by-side comparison of an A/B test, each also has a ``"variant"``, the name of the variant that wrote the
    answer.
    """

    min_picks = models.PositiveSmallIntegerField(default=1)
    """The fewest options that the person may pick.

    An answer of their own counts as one.
    """

    max_picks = models.PositiveSmallIntegerField(default=1)
    """The most options that the person may pick.

    An answer of their own counts as one.
    """

    allow_other = models.BooleanField(default=False)
    """Whether the person may write an answer of their own."""

    interview_session = models.ForeignKey(
        "interview.InterviewSession", on_delete=models.CASCADE, null=True, blank=True, related_name="content_choices"
    )
    """The Interview run that asked it, or null for a question of the LLM's."""

    step = models.CharField(max_length=50, blank=True, default="")
    """The name of the Interview's step that it asks, or empty."""

    experiment = models.CharField(max_length=EXPERIMENT_NAME_MAX_LENGTH, blank=True, default="")
    """
    The name of the LLMClient's A/B test that asked it, when it is a side-by-side comparison of two answers, or empty.

    Each of its options then names the variant that wrote it, in its ``variant`` key.
    """

    correct = models.BooleanField(null=True, blank=True)
    """Whether the answer to a quiz's step earned all of its points.

    Null for anything else.
    """

    points = models.FloatField(null=True, blank=True)
    """The points that the answer to a quiz's step earned.

    Null for anything else.
    """

    @property
    def offers_no_opinion(self) -> bool:
        """
        Return whether the person may answer that they have no opinion, beside picking one, both or neither.

        Every pair offers it, the LLM's and an A/B test's, except an Interview's, whose steps score the picks.

        :returns: True if "no opinion" is an answer.
        """
        if self.kind != self.Kinds.PAIR:
            return False
        return self.interview_session_id is None  # type: ignore[attr-defined]

    def __str__(self) -> str:
        """
        Return the question's session, message and kind.

        :returns: The text, e.g. ``42 - 3f9c - pair``.
        """
        return f"{self.prompt.pk} - {self.message_id} - {self.kind}"


class ContentChoiceAnswer(TimestampedModel):
    """
    The person's answer to a :class:`ContentChoice`.

    A question has at most one, and one that the person skipped has none. Like the question, it names no person.
    """

    content_choice = models.OneToOneField(ContentChoice, on_delete=models.CASCADE, related_name="answer")
    """The question."""

    picks = models.JSONField(default=list, encoder=json.SmarterJSONEncoder)
    """The numbers of the options that the person picked, from 1: ``[1, 2]`` is both of a pair, and ``[]`` neither."""

    other = models.TextField(blank=True, default="")
    """The answer that the person wrote themselves, as the LLM read it, or empty."""

    no_opinion = models.BooleanField(default=False)
    """
    Whether the person has no opinion either way on a pair.

    Such an answer has no picks. See :attr:`ContentChoice.offers_no_opinion`.
    """

    def __str__(self) -> str:
        """
        Return the question and the options that the person picked.

        :returns: The text, e.g. ``42 - 3f9c - pair - [1]``.
        """
        return f"{self.content_choice} - {self.picks}"


__all__ = ["ContentChoice", "ContentChoiceAnswer"]
