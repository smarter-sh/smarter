"""The AppSecret model, which stores the name of a Secret that a project's app requires."""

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

    This model stores the Secret's name and purpose, never its value. The user enters the value in a form on the project
    page, which saves it in a :class:`~smarter.apps.core.secret.models.Secret` that the user owns
    (:func:`smarter.apps.frontoffice.appbuilder.secrets.save_secret`).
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
        return f"AppSecret {self.pk} of project {self.project_id}"  # type: ignore[attr-defined]


__all__ = ["MAXIMUM_SECRET_DESCRIPTION_LENGTH", "MAXIMUM_SECRET_NAME_LENGTH", "AppSecret"]
