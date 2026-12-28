"""
The Visitor model: the person a profile belongs to, and the root of everything Smarter learns about them.

A row exists only when three things are true: the LLMClient's manifest turns on ``spec.config.profile`` or
``spec.config.memory``, the page that embeds the chat says that the person agreed to be profiled, and the person has
chatted at least once since. The row belongs to one LLMClient, so a person who uses two LLMClients is two unrelated
visitors, and neither LLMClient's owner can follow them to the other.

The row holds nothing that names the person. Its ``key`` is a keyed hash (see
:mod:`smarter.apps.backoffice.visitor.visitors.identity`): of the random id in an anonymous visitor's cookie, or, for a
signed-in user of the embedding application, of their chat sessions' ``end_user`` hash, so that their profile follows
them from device to device. ``consented_at`` and ``last_seen_at`` are refreshed at most hourly
(:data:`smarter.apps.backoffice.visitor.visitors.sessions.LAST_SEEN_PRECISION`), so that a busy chat doesn't write the
row on every prompt.

Everything else hangs off this row and is deleted with it: their
:class:`~smarter.apps.backoffice.visitor.models.VisitorPreference` and
:class:`~smarter.apps.backoffice.visitor.models.VisitorMemory` rows by cascade, and the link from their chat sessions
(``Prompt.visitor``), which is set to null, so that their sessions and votes stay without naming them. A visitor is
deleted when they ask to be forgotten (:mod:`smarter.apps.backoffice.visitor.visitors.forgetting`), or ``retentionDays``
after their last visit (:mod:`smarter.apps.backoffice.visitor.visitors.retention`).
"""

from django.db import models

from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.django.models import TimestampedModel


class Visitor(TimestampedModel):
    """
    A person whom an LLMClient profiles from their likes and dislikes, or remembers facts about.

    A visitor exists only for an LLMClient whose ``spec.config.profile`` or ``spec.config.memory`` turns them on, and
    only once the page that embeds the chat says that the person agreed to be profiled. Their chat sessions name them,
    and their profile is their :class:`~smarter.apps.backoffice.visitor.models.VisitorPreference` rows. It is deleted,
    with the profile, when they ask the LLMClient to forget them, or ``retentionDays`` after their last visit. The
    journal never names a visitor.
    """

    # pylint: disable=C0115
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["llmclient", "key"], name="visitor_visitor_unique"),
        ]

    llmclient = models.ForeignKey(LLMClient, on_delete=models.CASCADE, related_name="visitors")

    #: The hash that stands for the person: of the random id in their browser's cookie, or, for a signed-in user of
    #: the application that embeds the chat, their chat sessions' ``end_user``. See
    #: :func:`smarter.apps.backoffice.visitor.visitors.visitor_key`.
    key = models.CharField(max_length=64)

    #: Whether the person is a signed-in user of the application that embeds the chat, whose profile follows them from
    #: device to device, rather than one browser's.
    signed_in = models.BooleanField(default=False)

    #: When the person's page last said that they agreed to be profiled.
    consented_at = models.DateTimeField()

    #: When the person last chatted with the LLMClient. Their profile is deleted ``retentionDays`` after it.
    last_seen_at = models.DateTimeField(db_index=True)

    def __str__(self) -> str:
        """
        Return the visitor's name in the Django admin, made of ids because the row names no person.

        :returns: The LLMClient's id and the visitor's own, e.g. ``7 - 42``.
        """
        return f"{self.llmclient_id} - {self.pk}"  # type: ignore[attr-defined]


__all__ = ["Visitor"]
