"""
The :class:`FileEvent` model: the files that a FileLibraryPlugin showed in a chat session, and that were opened.

The plugin counts the rows to decide which files to show next.
"""

from django.db import models

from smarter.lib.django.models import TimestampedModel

from .prompt import Prompt


class FileEvent(TimestampedModel):
    """
    One file that a FileLibraryPlugin showed in a chat session, or one time that somebody opened it (ADR-040).

    A tool call's result shows each of its files once. Each time somebody follows a file's link, Smarter records the
    open, then redirects the browser to the file. The plugin's selection rules count these events, e.g. ``leastShown``
    shows next the files that were shown least often. Like the session's votes, an event belongs to the chat session,
    and so to its LLMClient, and names no person.
    """

    class Events(models.TextChoices):
        """What happened to the file."""

        SHOWN = "shown", "Shown"
        """A tool call's result showed the file."""

        OPENED = "opened", "Opened"
        """Somebody followed the file's link."""

    # pylint: disable=C0115
    class Meta:
        indexes = [
            models.Index(fields=["plugin", "event", "created_at"], name="prompt_fileevent_plugin_idx"),
        ]

    prompt = models.ForeignKey(Prompt, on_delete=models.CASCADE)
    """The chat session."""

    plugin = models.ForeignKey("llmtool.PluginMeta", on_delete=models.CASCADE)
    """The FileLibraryPlugin that holds the file."""

    key = models.CharField(max_length=1024)
    """The file's key in the plugin's storage, e.g. ``slides/week-1.pdf``."""

    event = models.CharField(max_length=16, choices=Events)
    """What happened: see :class:`Events`."""

    def __str__(self) -> str:
        """
        Return the event's session, plugin and kind.

        :returns: The text, e.g. ``42 - 7 - shown``.
        """
        return f"{self.prompt.pk} - {self.plugin.pk} - {self.event}"
