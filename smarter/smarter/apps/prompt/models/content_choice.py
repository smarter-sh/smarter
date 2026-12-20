"""ContentChoice and ContentChoiceAnswer models for the prompt app."""

from django.db import models

from smarter.lib import json
from smarter.lib.django.models import TimestampedModel

from .prompt import Prompt


class ContentChoice(TimestampedModel):
    """
    A question that the LLM asked in a chat session, with options to pick from: a pair, or a multiple choice.

    Its :class:`ContentChoiceAnswer` is the person's answer. A question without one was skipped, or still waits.
    It belongs to the chat session, and so to the session's LLMClient, and names no person.
    """

    class Kinds(models.TextChoices):
        """What the person is asked."""

        PAIR = "pair", "Pair"
        MULTIPLE_CHOICE = "multiple_choice", "Multiple choice"

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Content choices"
        constraints = [
            models.UniqueConstraint(fields=["prompt", "message_id"], name="prompt_content_choice_unique"),
        ]

    prompt = models.ForeignKey(Prompt, on_delete=models.CASCADE)

    #: The ``smarter_message_id`` of the LLM's message that asked it, in the session's history.
    message_id = models.CharField(max_length=64)

    #: The id of the LLM's tool call that asked it, which the answer answers.
    tool_call_id = models.CharField(max_length=255)

    kind = models.CharField(max_length=32, choices=Kinds)

    question = models.TextField()

    #: The options, in order: ``[{"title": "...", "content": "..."}]``.
    options = models.JSONField(default=list, encoder=json.SmarterJSONEncoder)

    #: The fewest and the most options that the person may pick. An answer of their own counts as one.
    min_picks = models.PositiveSmallIntegerField(default=1)
    max_picks = models.PositiveSmallIntegerField(default=1)

    #: Whether the person may write an answer of their own.
    allow_other = models.BooleanField(default=False)

    def __str__(self) -> str:
        return f"{self.prompt.pk} - {self.message_id} - {self.kind}"


class ContentChoiceAnswer(TimestampedModel):
    """A person's answer to a :class:`ContentChoice`."""

    content_choice = models.OneToOneField(ContentChoice, on_delete=models.CASCADE, related_name="answer")

    #: The numbers of the options that the person picked, from 1: ``[1, 2]`` is both of a pair, and ``[]`` neither.
    picks = models.JSONField(default=list, encoder=json.SmarterJSONEncoder)

    #: The answer that the person wrote themselves, as the LLM read it, or empty.
    other = models.TextField(blank=True, default="")

    def __str__(self) -> str:
        return f"{self.content_choice} - {self.picks}"


__all__ = ["ContentChoice", "ContentChoiceAnswer"]
