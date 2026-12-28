"""
The ContentDossier model: what Smarter learned about one piece of content that somebody voted on.

A vote is on a whole answer, but an answer can hold a text, images and charts, and a person who liked it may have liked
any of them. So each piece gets its own dossier, and a vote counts toward the traits of every piece in the answer. The
worker fills a dossier in the first time that a vote needs it (:mod:`smarter.apps.backoffice.visitor.dossiers`), and
every later vote on the same content, by anyone, reuses it: content is identified by ``content_key``, a hash of its kind
and its value, and is unique per LLMClient, so each piece of content costs one analysis at most.

``traits`` maps a label to its values, e.g.
``{"subject": ["landscape"], "style": ["photo"], "site": ["unsplash.com"]}``. Every label and value comes from the fixed
lists in :mod:`smarter.apps.backoffice.visitor.dossiers.vocabulary`, except ``site``, which is the host in an image's
url. None is copied from the words of the content, because profiles
are read back into the LLMClient's prompts, and a label copied from a web page could carry an instruction with it.

``analyzed_at`` is null until the analysis has run, and set even when the analysis failed, so that a failure is not paid
for again on every vote. A dossier belongs to the LLMClient and names no person: it is deleted with the LLMClient, not
with a visitor.
"""

from django.db import models

from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import json
from smarter.lib.django.models import TimestampedModel


class ContentDossier(TimestampedModel):
    """
    What Smarter learned about one piece of an LLMClient's content that a visitor liked or disliked.

    The content is an image, a chart or a text, which the worker analyzes once, whoever votes on it: see
    :mod:`smarter.apps.backoffice.visitor.dossiers`. Its traits are labels from a fixed list, never words copied from
    the content, so that a profile can't carry instructions from a web page into the LLM's prompt. It belongs to the
    LLMClient, and names no person.
    """

    class Kinds(models.TextChoices):
        """
        The kinds of content that an answer can hold, each of which is analyzed in its own way.

        See :func:`~smarter.apps.backoffice.visitor.dossiers.analysis.analyze`.
        """

        IMAGE = "image", "Image"
        """An image that the answer shows from a url.

        A vision model labels it, and its url names its site.
        """

        CHART = "chart", "Chart"
        """A Mermaid diagram, whose first keyword says what kind of diagram it is, without an LLM."""

        TEXT = "text", "Text"
        """The answer's own words, without its images and charts.

        An LLM labels them.
        """

    # pylint: disable=C0115
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["llmclient", "content_key"], name="visitor_contentdossier_unique"),
        ]

    llmclient = models.ForeignKey(LLMClient, on_delete=models.CASCADE, related_name="content_dossiers")

    #: The hash of the content: of an image's url, or of a chart's or a text's own content.
    content_key = models.CharField(max_length=64)

    kind = models.CharField(max_length=16, choices=Kinds)

    #: The image's url, or empty for a chart or a text.
    url = models.URLField(max_length=2048, blank=True, default="")

    #: The content's traits: each label's name and its values, e.g. ``{"subject": ["mountain"], "tone": ["warm"]}``.
    traits = models.JSONField(default=dict, blank=True, encoder=json.SmarterJSONEncoder)

    #: When the worker finished the analysis, whether or not it succeeded, or null while the content waits for it.
    analyzed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        """
        Return the dossier's LLMClient, kind and content, as the Django admin shows them.

        :returns: The LLMClient's id, the kind, and the first 12 digits of the content's hash, e.g.
            ``7 - image - 3fa9c1d27b04``.
        """
        return f"{self.llmclient_id} - {self.kind} - {self.content_key[:12]}"  # type: ignore[attr-defined]


__all__ = ["ContentDossier"]
