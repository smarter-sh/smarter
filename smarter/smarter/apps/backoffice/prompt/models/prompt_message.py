"""
The :class:`PromptMessage` model: one message of a chat session's thread.

:mod:`smarter.apps.backoffice.prompt.thread` reads and appends to the threads. Other modules use its functions, not the
model.
"""

from django.db import models

from smarter.lib import json
from smarter.lib.django.models import TimestampedModel

from .prompt import Prompt


class PromptMessage(TimestampedModel):
    """
    One message of a chat session's thread, at its place in the thread.

    A thread is the session's messages in order: the system prompt, the person's messages, the LLM's answers and tool
    calls, the tools' results, and Smarter's own notes. Each is saved as it is added, as one row, so a thread of n
    messages is n rows, and reading it back is ``ORDER BY sequence``. A message that changes later, e.g. a user
    message that an input guardrail redacts, is saved again at the same ``sequence``.

    The request that adds a message writes it to Redis at once, where the next prompt of the session reads it, and
    queues its row for smarter-worker. See :mod:`smarter.apps.backoffice.prompt.thread`.
    """

    # pylint: disable=C0115
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["prompt", "sequence"], name="prompt_promptmessage_unique"),
        ]
        ordering = ["prompt", "sequence"]

    prompt = models.ForeignKey(Prompt, on_delete=models.CASCADE)
    """The chat session."""

    sequence = models.PositiveIntegerField()
    """The message's place in the thread, counting from 0."""

    role = models.CharField(max_length=32, blank=True, default="")
    """The message's role, e.g. ``user``, ``assistant``, ``tool`` or ``smarter``, from the message itself."""

    message = models.JSONField(encoder=json.SmarterJSONEncoder)
    """The message, as the thread holds it."""

    def __str__(self) -> str:
        """
        Return the message's session, position and role, and never its text.

        :returns: The text, e.g. ``42 - 3 - assistant``.
        """
        return f"{self.prompt.pk} - {self.sequence} - {self.role}"
