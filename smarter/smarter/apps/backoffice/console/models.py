"""
Defines the web console's only model, :class:`OnboardingHint`, and the choices of its fields.

The onboarding hints point a new user to where to go next, and each must show only once. Storing what the user has seen
in the database, rather than in the browser, keeps that true when they sign in on another computer. See
:mod:`smarter.apps.backoffice.console.dashboard.views.onboarding`, whose api reads and writes the rows.
"""

from django.contrib.auth.models import User
from django.db import models

# our stuff
from smarter.lib.django.models import TimestampedModel


class OnboardingHints(models.TextChoices):
    """
    The web console's onboarding hints, which point a new user to where to go next.

    Each id is also in the React package ``@smarter/onboarding``, ``OnboardingHints`` in its
    ``src/lib/const.ts``, which shows them.
    """

    SIDEBAR_LLMCLIENTS = "sidebar_llmclients", "The sidebar's LLM Clients link"
    """Points to the sidebar's link to the list of LLMClients."""

    LLMCLIENT_WEATHER = "llmclient_weather", "The Get Weather LLMClient in the list of LLMClients"
    """Points to the Get Weather example in the list of LLMClients."""

    WORKBENCH_TOUR = "workbench_tour", "The guided tour of the Prompt Engineer's Workbench"
    """Offers the guided tour of the Prompt Engineer's Workbench."""

    APP_BUILDER_TOUR = "app_builder_tour", "The guided tour of App Builder"
    """Offers the guided tour of App Builder."""


class OnboardingOutcomes(models.TextChoices):
    """
    What the user did with an onboarding hint.

    Any of them ends the hint: it never shows by itself again.
    """

    CLICKED = "clicked", "Clicked what the hint pointed to"
    """The user followed the hint to what it points to."""

    DISMISSED = "dismissed", "Dismissed the hint"
    """The user closed the hint."""

    COMPLETED = "completed", "Completed the tour"
    """The user finished the tour that the hint offers."""

    VISITED = "visited", "Was already where the hint points to"
    """The user was already on the page that the hint points to."""


class OnboardingHint(TimestampedModel):
    """
    An onboarding hint that a user has seen, and what they did with it.

    A hint shows by itself until the user has a row for it, in any of their accounts, so that it
    shows once per user, on any device. ``created_at`` is when they first saw it to the end.

    :param user: The Django user.
    :param hint: The hint, one of :class:`OnboardingHints`.
    :param outcome: What the user did with it, one of :class:`OnboardingOutcomes`.
    """

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="onboarding_hints")
    hint = models.CharField(max_length=64, choices=OnboardingHints)
    outcome = models.CharField(max_length=32, choices=OnboardingOutcomes)

    class Meta:
        """The names in the Django admin, and one row for each hint of a user."""

        verbose_name = "Onboarding Hint"
        verbose_name_plural = "Onboarding Hints"
        constraints = [
            models.UniqueConstraint(fields=["user", "hint"], name="console_onboardinghint_unique"),
        ]

    def __str__(self) -> str:
        """Return the user, the hint and its outcome."""
        return f"{self.user}: {self.hint} ({self.outcome})"
