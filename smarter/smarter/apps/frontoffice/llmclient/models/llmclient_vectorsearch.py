"""The LLMClientVectorsearches model, which links an LLMClient to its Vectorsearches."""

from django.db import models

from smarter.apps.backoffice.vectorsearch.models import Vectorsearch
from smarter.lib.django.models import TimestampedModel

from .llmclient import LLMClient


class LLMClientVectorsearches(TimestampedModel):
    """
    A link from an LLMClient to a Vectorsearch, which it offers the LLM as a tool.

    The links are the entries of the manifest's ``spec.vectorsearches``. The tool's only argument is a search query, and
    its result is the chunks of the Vectorstore that are closest to the query in meaning. See
    :mod:`smarter.apps.backoffice.vectorsearch.toolkit`.

    .. code-block:: python

        LLMClientVectorsearches.objects.create(llmclient=llmclient, vectorsearch=vectorsearch)
        vectorsearches = LLMClientVectorsearches.vectorsearches_for(llmclient)
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "LLMClient Vectorsearches"
        constraints = [
            models.UniqueConstraint(
                fields=["llmclient", "vectorsearch"], name="llmclient_llmclientvectorsearches_unique"
            ),
        ]

    #: The LLMClient that offers the tool.
    llmclient = models.ForeignKey(LLMClient, on_delete=models.CASCADE)

    #: The Vectorsearch that the tool runs.
    vectorsearch = models.ForeignKey(
        Vectorsearch,
        on_delete=models.CASCADE,
        related_name="llmclient_vectorsearches",
        help_text="The Vectorsearch.",
    )

    @classmethod
    def vectorsearches_for(cls, llmclient: LLMClient) -> list[Vectorsearch]:
        """
        Return the enabled Vectorsearches of an LLMClient, in order of name.

        :param llmclient: The LLMClient.
        :returns: The Vectorsearches, with their Vectorstores loaded.
        """
        links = (
            cls.objects.filter(llmclient=llmclient, vectorsearch__is_enabled=True)
            .select_related("vectorsearch", "vectorsearch__vectorstore")
            .order_by("vectorsearch__name")
        )
        vectorsearches = [link.vectorsearch for link in links]
        return vectorsearches


__all__ = [
    "LLMClientVectorsearches",
]
