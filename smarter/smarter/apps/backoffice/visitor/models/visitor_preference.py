"""
The VisitorPreference model: one row of a visitor's profile, how often they liked and disliked one trait's value.

A trait is either a dossier's label, e.g. ``tone`` with the value ``warm``, or a tool's parameter, named
``tool:<function>:<parameter>``, e.g. ``tool:generate_image:style`` with the value ``watercolor``
(:mod:`smarter.apps.backoffice.visitor.profiles.tools`). ``likes`` and ``dislikes`` are counted separately rather than
netted, so that a value somebody votes on often, both ways, reads differently from one they never saw.

The rows are derived, never edited: after each of the visitor's votes, the worker counts the whole profile again from
their latest votes and replaces every row in one transaction (:mod:`smarter.apps.backoffice.visitor.profiles.counting`).
So a vote that is changed or withdrawn is counted as it is now, and the rows can always be rebuilt from the votes. They
are deleted with their visitor.
"""

from django.db import models

from smarter.lib.django.models import TimestampedModel

from .visitor import Visitor


class VisitorPreference(TimestampedModel):
    """
    How often a visitor liked and disliked content with one trait, or a tool call with one parameter's value.

    A visitor's rows are their profile. The worker counts them from the visitor's votes and their content's
    :class:`~smarter.apps.backoffice.visitor.models.ContentDossier`, and the LLMClient reads the best and worst of them
    into its prompts.
    """

    # pylint: disable=C0115
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["visitor", "trait", "value"], name="visitor_visitorpreference_unique"),
        ]

    visitor = models.ForeignKey(Visitor, on_delete=models.CASCADE, related_name="preferences")

    #: The label, e.g. ``tone``, or a tool's parameter, e.g. ``tool:generate_image:style``.
    trait = models.CharField(max_length=255)

    #: The label's value, e.g. ``warm``, or the parameter's, e.g. ``watercolor``.
    value = models.CharField(max_length=255)

    likes = models.PositiveIntegerField(default=0)
    dislikes = models.PositiveIntegerField(default=0)

    def __str__(self) -> str:
        """
        Return the preference and its counts, as the Django admin shows them.

        :returns: The visitor's id, the trait and its value, and the likes and dislikes, e.g. ``42 - tone=warm: +5 -1``.
        """
        return f"{self.visitor_id} - {self.trait}={self.value}: +{self.likes} -{self.dislikes}"  # type: ignore[attr-defined]


__all__ = ["VisitorPreference"]
