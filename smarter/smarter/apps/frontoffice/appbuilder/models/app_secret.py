"""The AppSecret model: a Secret that a project's app needs, by name, which the person enters in a form of the page."""

from django.db import models

from smarter.lib.django.models import TimestampedModel

from .app_project import AppProject

MAXIMUM_SECRET_NAME_LENGTH = 50
"""The most characters of a Secret's name: SAM's own limit of ``metadata.name``."""

MAXIMUM_SECRET_DESCRIPTION_LENGTH = 500
"""The most characters of what a Secret is for."""


class AppSecret(TimestampedModel):
    """
    A Secret that a project's app needs, e.g. the password of the clinic's database.

    It holds the Secret's name and what it is for, never its value: the person types that in a form of the page, which
    saves it in a :class:`~smarter.apps.core.secret.models.Secret` of theirs
    (:func:`smarter.apps.frontoffice.appbuilder.secrets.save_secret`).
    """

    # pylint: disable=C0115
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["project", "name"], name="appbuilder_appsecret_unique"),
        ]

    project = models.ForeignKey(AppProject, on_delete=models.CASCADE, related_name="secrets")

    #: The Secret's name, by which the manifests refer to it.
    name = models.CharField(max_length=MAXIMUM_SECRET_NAME_LENGTH)

    #: What it is for, and where the person finds it.
    description = models.CharField(max_length=MAXIMUM_SECRET_DESCRIPTION_LENGTH, default="", blank=True)

    def __str__(self) -> str:
        return f"AppSecret {self.pk} of project {self.project_id}"  # type: ignore[attr-defined]


__all__ = ["MAXIMUM_SECRET_DESCRIPTION_LENGTH", "MAXIMUM_SECRET_NAME_LENGTH", "AppSecret"]
