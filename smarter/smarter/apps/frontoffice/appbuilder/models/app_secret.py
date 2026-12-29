"""
The Secrets of an app: which passwords and API keys App Builder has requested from the user.

App Builder's LLM requests a credential by name, and the user enters the value in a form on the page of the project.
:class:`AppSecret` stores the request, so that the page knows which forms to display, and App Builder knows which
Secrets the app requires. :mod:`smarter.apps.frontoffice.appbuilder.secrets` explains the process.
"""

from django.db import models

from smarter.lib.django.models import TimestampedModel

from .app_project import AppProject

MAXIMUM_SECRET_NAME_LENGTH = 50
"""The maximum length of a Secret's name, in characters, which is SAM's limit for ``metadata.name``."""

MAXIMUM_SECRET_DESCRIPTION_LENGTH = 500
"""The maximum length of a Secret's description, in characters."""


class AppSecret(TimestampedModel):
    """
    A Secret that a project's app requires, e.g. the password of a clinic's database.

    The row contains the Secret's name, and a description of its purpose, and never its value. The value is stored,
    encrypted, in a :class:`~smarter.apps.core.secret.models.Secret` of the same name that the user owns, which
    :func:`smarter.apps.frontoffice.appbuilder.secrets.save_secret` creates.
    """

    # pylint: disable=C0115
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["project", "name"], name="appbuilder_appsecret_unique"),
        ]

    project = models.ForeignKey(AppProject, on_delete=models.CASCADE, related_name="secrets")

    #: The Secret's name, by which the app's manifests reference it.
    name = models.CharField(max_length=MAXIMUM_SECRET_NAME_LENGTH)

    #: The Secret's purpose, and where the user can obtain its value.
    description = models.CharField(max_length=MAXIMUM_SECRET_DESCRIPTION_LENGTH, default="", blank=True)

    def __str__(self) -> str:
        """Return the ids of the requirement and its project, without the Secret's name, which is private."""
        return f"AppSecret {self.pk} of project {self.project_id}"  # type: ignore[attr-defined]


__all__ = ["MAXIMUM_SECRET_DESCRIPTION_LENGTH", "MAXIMUM_SECRET_NAME_LENGTH", "AppSecret"]
