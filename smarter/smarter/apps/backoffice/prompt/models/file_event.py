"""FileEvent model for the prompt app: what a FileLibraryPlugin showed in a chat session, and what was opened."""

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
        """Whether the file was shown, in a tool call's result, or opened, through its link."""

        SHOWN = "shown", "Shown"
        OPENED = "opened", "Opened"

    # pylint: disable=C0115
    class Meta:
        indexes = [
            models.Index(fields=["plugin", "event", "created_at"], name="prompt_fileevent_plugin_idx"),
        ]

    prompt = models.ForeignKey(Prompt, on_delete=models.CASCADE)
    plugin = models.ForeignKey("llmtool.PluginMeta", on_delete=models.CASCADE)

    #: The file's key in the plugin's storage, e.g. ``slides/week-1.pdf``.
    key = models.CharField(max_length=1024)

    event = models.CharField(max_length=16, choices=Events)

    def __str__(self) -> str:
        return f"{self.prompt.pk} - {self.plugin.pk} - {self.event}"
