"""
The visitors' profiles: what an LLMClient learns about the tastes of the people who chat with it.

An LLMClient whose manifest turns on ``spec.config.profile`` learns from each visitor's likes and dislikes, and uses
what it learns to choose what it shows them next: the tone and length of its answers, the images that it picks from a
search, and the values that it gives its tools. Three models hold a profile, each answering one question:

- :class:`Visitor` is **who** the profile belongs to, and the root of everything else. A visitor exists only once the
  page that embeds the chat says that the person agreed to be profiled, and it belongs to one LLMClient, so that a
  person who visits two LLMClients is two strangers to them. It holds no name, email address or cookie, only a keyed
  hash that stands for the person: of the random id in their browser's cookie, or, for a signed-in user of the
  application that embeds the chat, of their user id, whose profile then follows them from device to device. Their
  chat sessions (:class:`~smarter.apps.prompt.models.Prompt`) name them, which is how their votes reach their
  profile.
- :class:`ContentDossier` is **what** they voted on: an image, a chart or a text, which the worker analyzes once,
  whoever votes on it, and describes with labels from a fixed list (``subject``, ``style``, ``tone``, ...). Labels
  from a fixed list, never words copied from the content, are what keep a web page's text from reaching the LLM's
  prompt through a profile.
- :class:`VisitorPreference` is **how they feel** about it: for one visitor, how often they liked and disliked content
  with one label, or a tool call with one value of a parameter. A visitor's rows are their profile, which the worker
  counts again from their votes after each one.

A profile is deleted with its visitor, which happens in two ways: at once, when the person asks the LLMClient to forget
them, and otherwise ``retentionDays`` after their last visit. Their chat sessions and votes stay, and no longer name
them, and the journal never names a visitor at all. See :mod:`smarter.apps.prompt.visitors` for how a visitor is
recognized, and how consent is given and withdrawn.
"""

from django.db import models

from smarter.apps.llmclient.models import LLMClient
from smarter.lib import json
from smarter.lib.django.models import TimestampedModel


class Visitor(TimestampedModel):
    """
    A person whose tastes an LLMClient profiles, from their likes and dislikes: see :mod:`smarter.apps.prompt.visitors`.

    A visitor exists only for an LLMClient whose ``spec.config.profile`` turns profiles on, and only once the page that
    embeds the chat says that the person agreed to be profiled. Their chat sessions name them, and their profile is
    their :class:`VisitorPreference` rows. It is deleted, with the profile, when they ask the LLMClient to forget them,
    or ``retentionDays`` after their last visit. The journal never names a visitor.
    """

    # pylint: disable=C0115
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["llmclient", "key"], name="prompt_visitor_unique"),
        ]

    llmclient = models.ForeignKey(LLMClient, on_delete=models.CASCADE, related_name="visitors")

    #: The hash that stands for the person: of the random id in their browser's cookie, or, for a signed-in user of
    #: the application that embeds the chat, their chat sessions' ``end_user``. See
    #: :func:`smarter.apps.prompt.visitors.visitor_key`.
    key = models.CharField(max_length=64)

    #: Whether the person is a signed-in user of the application that embeds the chat, whose profile follows them from
    #: device to device, rather than one browser's.
    signed_in = models.BooleanField(default=False)

    #: When the person's page last said that they agreed to be profiled.
    consented_at = models.DateTimeField()

    #: When the person last chatted with the LLMClient. Their profile is deleted ``retentionDays`` after it.
    last_seen_at = models.DateTimeField(db_index=True)

    def __str__(self) -> str:
        return f"{self.llmclient_id} - {self.pk}"  # type: ignore[attr-defined]


class ContentDossier(TimestampedModel):
    """
    What Smarter learned about one piece of an LLMClient's content that a visitor liked or disliked.

    The content is an image, a chart or a text, which the worker analyzes once, whoever votes on it: see
    :mod:`smarter.apps.prompt.dossiers`. Its traits are labels from a fixed list, never words copied from the content,
    so that a profile can't carry instructions from a web page into the LLM's prompt. It belongs to the LLMClient, and
    names no person.
    """

    class Kinds(models.TextChoices):
        """What the content is."""

        IMAGE = "image", "Image"
        CHART = "chart", "Chart"
        TEXT = "text", "Text"

    # pylint: disable=C0115
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["llmclient", "content_key"], name="prompt_content_dossier_unique"),
        ]

    llmclient = models.ForeignKey(LLMClient, on_delete=models.CASCADE, related_name="content_dossiers")

    #: The hash of the content: of an image's url, or of a chart's or a text's own content.
    content_key = models.CharField(max_length=64)

    kind = models.CharField(max_length=16, choices=Kinds)

    #: The image's url, or empty for a chart or a text.
    url = models.URLField(max_length=2048, blank=True, default="")

    #: The content's traits: each label's name and its values, e.g. ``{"subject": ["mountain"], "tone": ["warm"]}``.
    traits = models.JSONField(default=dict, blank=True, encoder=json.SmarterJSONEncoder)

    #: When the worker finished the analysis, or null while it waits or after it failed.
    analyzed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"{self.llmclient_id} - {self.kind} - {self.content_key[:12]}"  # type: ignore[attr-defined]


class VisitorPreference(TimestampedModel):
    """
    How often a visitor liked and disliked content with one trait, or a tool call with one parameter's value.

    A visitor's rows are their profile. The worker counts them from the visitor's votes and their content's
    :class:`ContentDossier`, and the LLMClient reads the best and worst of them into its prompts.
    """

    # pylint: disable=C0115
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["visitor", "trait", "value"], name="prompt_visitor_preference_unique"),
        ]

    visitor = models.ForeignKey(Visitor, on_delete=models.CASCADE, related_name="preferences")

    #: The label, e.g. ``tone``, or a tool's parameter, e.g. ``tool:generate_image:style``.
    trait = models.CharField(max_length=255)

    #: The label's value, e.g. ``warm``, or the parameter's, e.g. ``watercolor``.
    value = models.CharField(max_length=255)

    likes = models.PositiveIntegerField(default=0)
    dislikes = models.PositiveIntegerField(default=0)

    def __str__(self) -> str:
        return f"{self.visitor_id} - {self.trait}={self.value}: +{self.likes} -{self.dislikes}"  # type: ignore[attr-defined]


__all__ = ["ContentDossier", "Visitor", "VisitorPreference"]
