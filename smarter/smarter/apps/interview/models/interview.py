"""
Interview models.

- :class:`Interview`: a survey or a quiz, configured by an Interview manifest.
"""

from django.db import models

from smarter.apps.account.models import MetaDataWithOwnershipModel
from smarter.lib.typing import SmarterDictType


class InterviewMode(models.TextChoices):
    """What an Interview is for."""

    SURVEY = "survey", "Survey"
    QUIZ = "quiz", "Quiz"


class Interview(MetaDataWithOwnershipModel):
    """
    A survey or a quiz, that an LLMClient holds with a person in its chat.

    The fields are set by the Interview manifest's ``spec``. ``quiz`` and ``steps`` hold the manifest's sections as
    they were applied, with their manifest names, e.g. ``passingScore`` and ``goTo``, without the fields that were
    left out.
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Interviews"
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="interview_interview_unique"),
        ]

    mode = models.CharField(max_length=16, choices=InterviewMode)
    start = models.CharField(
        max_length=50, blank=True, default="", help_text="The name of the first step, or empty for the first one."
    )
    quiz = models.JSONField(
        blank=True,
        null=True,
        help_text="The rules of a quiz: passingScore, showAnswers, maxAttempts and timeLimitMinutes. Null for a survey.",
    )
    steps = models.JSONField(default=list, help_text="The steps, in the order of the manifest.")

    @property
    def quiz_settings(self) -> SmarterDictType:
        """The rules of a quiz, from ``quiz``: an empty dict for a survey."""
        return self.quiz if isinstance(self.quiz, dict) else {}


__all__ = ["Interview", "InterviewMode"]
