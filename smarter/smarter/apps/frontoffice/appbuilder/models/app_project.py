"""
The project: an app that a user builds with App Builder.

:class:`AppProject` is the table to which everything else about an app refers: its files, its records, and the names of
its Secrets. To create, find, open or delete a project, use the functions in
:mod:`smarter.apps.frontoffice.appbuilder.projects`, which keep each project private to its owner and send the signals
on which other modules depend.
"""

from django.db import models

from smarter.apps.core.account.models import UserProfile
from smarter.lib.django.models import TimestampedModel

MAXIMUM_NAME_LENGTH = 100
"""The most characters of a project's name."""

MAXIMUM_DESCRIPTION_LENGTH = 500
"""The most characters of a project's description."""


MAXIMUM_FOLDER_NAME_LENGTH = 255
"""The most characters of the name of a project's folder."""


class AppProject(TimestampedModel):
    """
    An app that a user builds with App Builder, and the user's one conversation about it.

    ``user_profile`` is the project's owner, in the account that is charged for the conversation. The project is private
    to its owner.

    ``prompt`` is the chat session of the conversation, or None before the user first opens the project, and after the
    user deletes the conversation. :attr:`~smarter.apps.backoffice.prompt.models.Prompt.is_permanent` exempts the
    session from the purge of old prompt history.

    ``folder_id`` and ``folder_name`` identify the folder on the user's computer that was last connected to the project.
    """

    # pylint: disable=C0115
    class Meta:
        indexes = [
            models.Index(fields=["user_profile", "-updated_at"], name="appbuilder_newest_idx"),
        ]

    #: The person whose app it is, in the account that pays for the conversation.
    user_profile = models.ForeignKey(UserProfile, on_delete=models.CASCADE, related_name="app_projects")

    #: The app's name, as people read it.
    name = models.CharField(max_length=MAXIMUM_NAME_LENGTH)

    #: What the app does, in a sentence or two.
    description = models.CharField(max_length=MAXIMUM_DESCRIPTION_LENGTH, default="", blank=True)

    #: The conversation's chat session, or null until the project is opened, and after App Builder's LLMClient was
    #: deleted, with its sessions. The project outlives it, and gets a new one.
    prompt = models.OneToOneField(
        "prompt.Prompt", on_delete=models.SET_NULL, null=True, blank=True, related_name="app_project"
    )

    #: The random id of the folder that ``smarter app connect`` last connected, which the folder keeps too, or empty.
    folder_id = models.CharField(max_length=32, default="", blank=True)

    #: That folder's own name, without the path to it, or empty.
    folder_name = models.CharField(max_length=MAXIMUM_FOLDER_NAME_LENGTH, default="", blank=True)

    def __str__(self) -> str:
        # the name says what the person is building, which is private.
        """Return the project's id, without its name, which is private."""
        return f"AppProject {self.pk}"


__all__ = ["MAXIMUM_DESCRIPTION_LENGTH", "MAXIMUM_FOLDER_NAME_LENGTH", "MAXIMUM_NAME_LENGTH", "AppProject"]
