"""
The :class:`ExperimentAssignment` model: the variant of an A/B test that answers a chat session.

:mod:`smarter.apps.backoffice.prompt.experiments.split` assigns the variants, and
:mod:`smarter.apps.backoffice.prompt.experiments.sessions` applies them.
"""

from django.db import models

from smarter.apps.frontoffice.llmclient.const import EXPERIMENT_NAME_MAX_LENGTH
from smarter.lib.django.models import TimestampedModel

from .prompt import Prompt


class ExperimentAssignment(TimestampedModel):
    """
    The variant of an LLMClient's split A/B test that answers a chat session.

    A session is assigned a variant when it first needs one, and keeps it, so that a person isn't answered by two
    configurations in one conversation. There is at most one per session and experiment: a new experiment, with a new
    name, assigns the session again. It belongs to the chat session, and so to the session's LLMClient, and names no
    person. See :mod:`smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.experiment`.
    """

    # pylint: disable=C0115
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["prompt", "experiment"], name="prompt_experiment_assignment_unique"),
        ]

    prompt = models.ForeignKey(Prompt, on_delete=models.CASCADE, related_name="experiment_assignments")
    """The chat session."""

    experiment = models.CharField(max_length=EXPERIMENT_NAME_MAX_LENGTH)
    """The experiment's name, ``spec.config.experiment.name`` when the session was assigned."""

    variant = models.CharField(max_length=EXPERIMENT_NAME_MAX_LENGTH)
    """``a``, the control, or the name of one of the experiment's variants."""

    def __str__(self) -> str:
        """
        Return the assignment's session, experiment and variant.

        :returns: The text, e.g. ``42 - shorter-answers - b``.
        """
        return f"{self.prompt.pk} - {self.experiment} - {self.variant}"


__all__ = ["ExperimentAssignment"]
