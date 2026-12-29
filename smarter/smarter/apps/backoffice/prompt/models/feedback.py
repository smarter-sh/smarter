"""
The :class:`Feedback` model: a person's vote on one of the LLM's messages.

:class:`~smarter.apps.backoffice.prompt.views.detailviews.prompt_feedback_view.PromptFeedbackView` records the votes.
"""

from django.db import models

from smarter.lib.django.models import TimestampedModel

from .prompt import Prompt


class Feedback(TimestampedModel):
    """
    A person's vote on one of the LLM's messages in a chat session: a like, a dislike, or no opinion either way.

    A vote of no opinion counts in an A/B test as much as the others. There is at most one vote per message: a person
    who changes their mind changes it, and one who withdraws it deletes it. It belongs to the chat session, and so to
    the session's LLMClient, and names no person.
    """

    class Votes(models.TextChoices):
        """The person's opinion of the message."""

        LIKE = "like", "Like"
        """The person likes the message."""

        DISLIKE = "dislike", "Dislike"
        """The person dislikes the message."""

        NEUTRAL = "neutral", "No opinion"
        """The person has no opinion either way."""

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Feedback"
        constraints = [
            models.UniqueConstraint(fields=["prompt", "message_id"], name="prompt_feedback_unique"),
        ]

    prompt = models.ForeignKey(Prompt, on_delete=models.CASCADE)
    """The chat session."""

    message_id = models.CharField(max_length=64)
    """The ``smarter_message_id`` of the LLM's message, in the session's history."""

    vote = models.CharField(max_length=16, choices=Votes)
    """The vote: see :class:`Votes`."""

    def __str__(self) -> str:
        """
        Return the vote's session, message and value.

        :returns: The text, e.g. ``42 - 3f9c - like``.
        """
        return f"{self.prompt.pk} - {self.message_id} - {self.vote}"
