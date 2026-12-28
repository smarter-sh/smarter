"""The Vectorsearch model, a saved search of a Vectorstore, and the search types that it can use."""

from django.core.exceptions import ValidationError
from django.db import models

from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
from smarter.apps.core.account.models import (
    MetaDataWithOwnershipModel,
)
from smarter.apps.core.secret.models import Secret
from smarter.lib import logging
from smarter.lib.django.waffle.switches import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.VECTORSEARCH_LOGGING])


class VectorsearchSearchType(models.TextChoices):
    """How a Vectorsearch chooses the passages that it returns."""

    SIMILARITY = "similarity", "Similarity"
    """The ``k`` passages that are most similar to the query."""

    SIMILARITY_SCORE_THRESHOLD = "similarity_score_threshold", "Similarity w/ Score Threshold"
    """The most similar passages, of those whose relevance score reaches ``score_threshold``."""

    MMR = "mmr", "Maximal Marginal Relevance"
    """The passages chosen by maximal marginal relevance, which weighs their relevance against their diversity."""


class Vectorsearch(MetaDataWithOwnershipModel):
    """
    A saved search of one Vectorstore: how many passages it returns, how it chooses them, and which it considers.

    It holds no documents or embeddings, which are the Vectorstore's, and generates no text. An LLMClient that lists it
    in its manifest's ``spec.vectorsearches`` offers it to the LLM as a search tool. The LLM calls the tool with a query
    of its own, and answers from the passages that the search returns, i.e. with retrieval-augmented generation (RAG).
    See :mod:`smarter.apps.backoffice.vectorsearch.toolkit`.
    """

    vectorstore = models.ForeignKey(
        VectorstoreMeta,
        on_delete=models.PROTECT,
        related_name="vectorsearches",
        help_text="The locally-hosted VectorstoreMeta this search queries against.",
    )
    auth_secret = models.ForeignKey(
        Secret,
        on_delete=models.PROTECT,
        related_name="vectorsearches",
        null=True,
        blank=True,
        help_text="Optional credential used to authenticate against the VectorstoreMeta, if required.",
    )

    search_type = models.CharField(
        max_length=32,
        choices=VectorsearchSearchType,
        default=VectorsearchSearchType.SIMILARITY,
        help_text="The retrieval strategy to use when querying the VectorstoreMeta.",
    )
    k = models.PositiveSmallIntegerField(
        default=4,
        help_text="Number of top results to return from the search.",
    )
    score_threshold = models.FloatField(
        null=True,
        blank=True,
        help_text=(
            "Minimum relevance score (0.0-1.0) a result must meet to be included. "
            f"Only applicable when search_type='{VectorsearchSearchType.SIMILARITY_SCORE_THRESHOLD}'."
        ),
    )
    fetch_k = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Number of candidate documents to fetch before applying MMR re-ranking. "
            f"Only applicable when search_type='{VectorsearchSearchType.MMR}'."
        ),
    )
    lambda_mult = models.FloatField(
        null=True,
        blank=True,
        help_text=(
            "Diversity vs. relevance trade-off for MMR, between 0.0 (max diversity) and 1.0 (max relevance). "
            f"Only applicable when search_type='{VectorsearchSearchType.MMR}'."
        ),
    )
    metadata_filter = models.JSONField(
        null=True,
        blank=True,
        help_text="Optional metadata filter applied to the VectorstoreMeta query, e.g. {'source': 'faq'}.",
    )
    is_enabled = models.BooleanField(
        default=True,
        help_text="Whether this Vectorsearch is active and eligible to be queried.",
    )

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Vectorsearches"
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="vectorsearch_vectorsearch_unique"),
        ]

    def clean(self):
        """
        Validate the search parameters against ``search_type``.

        - ``k`` must be positive.
        - ``score_threshold`` is required for, and only valid with, ``similarity_score_threshold``.
        - ``fetch_k`` and ``lambda_mult`` are only valid with ``mmr``. ``fetch_k`` must be at least ``k``, and
          ``lambda_mult`` between 0.0 and 1.0.

        :raises ValidationError: If a parameter does not suit the search type.
        """
        super().clean()

        if self.k is not None and self.k < 1:
            raise ValidationError({"k": "k must be a positive integer."})

        if self.search_type == VectorsearchSearchType.SIMILARITY_SCORE_THRESHOLD:
            if self.score_threshold is None:
                raise ValidationError(
                    {"score_threshold": "score_threshold is required when search_type is similarity_score_threshold."}
                )
        elif self.score_threshold is not None:
            raise ValidationError(
                {"score_threshold": "score_threshold is only valid when search_type is similarity_score_threshold."}
            )

        if self.search_type == VectorsearchSearchType.MMR:
            if self.fetch_k is not None and self.fetch_k < self.k:
                raise ValidationError({"fetch_k": "fetch_k must be greater than or equal to k."})
            if self.lambda_mult is not None and not 0.0 <= self.lambda_mult <= 1.0:
                raise ValidationError({"lambda_mult": "lambda_mult must be between 0.0 and 1.0."})
        else:
            if self.fetch_k is not None:
                raise ValidationError({"fetch_k": "fetch_k is only valid when search_type is mmr."})
            if self.lambda_mult is not None:
                raise ValidationError({"lambda_mult": "lambda_mult is only valid when search_type is mmr."})

    def __str__(self) -> str:
        """Return the names of the Vectorsearch and its Vectorstore, and the search type, for logs and the admin."""
        return f"{self.name} -> {self.vectorstore} ({self.search_type})"


__all__ = ["Vectorsearch", "VectorsearchSearchType"]
