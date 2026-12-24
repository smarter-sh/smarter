"""Feedback model for the prompt app."""

from django.db import models

from smarter.lib.django.models import TimestampedModel

from .prompt import Prompt


class Feedback(TimestampedModel):
    """
    A person's like or dislike of one of the LLM's messages in a chat session, or their vote that they have no opinion.

    either way, which weighs as much in an A/B test as the others.

    There is at most one per message: a person who changes their mind changes it, and one who withdraws it deletes it.
    It belongs to the chat session, and so to the session's LLMClient, and names no person.
    """

    class Votes(models.TextChoices):
        """Whether the person likes the message, dislikes it, or has no opinion either way."""

        LIKE = "like", "Like"
        DISLIKE = "dislike", "Dislike"
        NEUTRAL = "neutral", "No opinion"

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Feedback"
        constraints = [
            models.UniqueConstraint(fields=["prompt", "message_id"], name="prompt_feedback_unique"),
        ]

    prompt = models.ForeignKey(Prompt, on_delete=models.CASCADE)

    #: The ``smarter_message_id`` of the LLM's message, in the session's history.
    message_id = models.CharField(max_length=64)

    vote = models.CharField(max_length=16, choices=Votes)

    def __str__(self) -> str:
        return f"{self.prompt.pk} - {self.message_id} - {self.vote}"
