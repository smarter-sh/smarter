"""
The ``spec`` section of a Vectorsearch manifest.

The spec names the Vectorstore to search, and says which of its passages a search returns, for example:

.. code-block:: yaml

    spec:
      config:
        vectorstoreName: company_handbook
        searchType: mmr
        k: 4
        fetchK: 20
"""

import os
from typing import ClassVar, Optional

from pydantic import Field, field_validator, model_validator

from smarter.apps.backoffice.vectorsearch.models import VectorsearchSearchType
from smarter.apps.core.manifest.models import (
    AbstractSAMOwnedSpecBase,
    AbstractSAMSpecBase,
)

from .const import (
    MANIFEST_KIND,
)

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"
"""The name of this section in the models' error messages."""


class SAMVectorsearchSpecConfig(AbstractSAMSpecBase):
    """The Vectorstore that is searched, and which of its passages are returned."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".configuration"

    # --- target ---
    vectorstore_name: str = Field(
        ...,
        description="The name of the Vectorstore to search.",
    )
    auth_secret_name: Optional[str] = Field(
        default=None,
        description="The name of the Secret that holds the credential for the Vectorstore, if it requires one.",
    )

    # --- retrieval strategy ---
    search_type: VectorsearchSearchType = Field(
        default=VectorsearchSearchType.SIMILARITY,
        description=(
            "How passages are chosen: by similarity, by similarity above a threshold, or by maximal marginal "
            "relevance (mmr), which avoids near-duplicates."
        ),
    )
    k: int = Field(
        default=4,
        gt=0,
        description="The number of passages that a search returns.",
    )
    score_threshold: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description=(
            "The lowest relevance score at which a passage is returned. Only with the search_type "
            "similarity_score_threshold."
        ),
    )
    fetch_k: Optional[int] = Field(
        default=None,
        gt=0,
        description=(
            "The number of passages to fetch before they are re-ranked for diversity. Only with the search_type " "mmr."
        ),
    )
    lambda_mult: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description=(
            "The balance between diversity and relevance, from 0, the most diverse, to 1, the most relevant. Only"
            " with the search_type mmr."
        ),
    )

    # --- scoping ---
    metadata_filter: Optional[dict] = Field(
        default=None,
        description="The metadata that a passage must have to be returned, e.g. {'source': 'faq'}.",
    )
    is_enabled: bool = Field(
        default=True,
        description="Whether the Vectorsearch can be used.",
    )

    @field_validator("vectorstore_name", "auth_secret_name")
    @classmethod
    def strip_and_validate_name(cls, value: Optional[str]) -> Optional[str]:
        """
        Strip whitespace from ``vectorstore_name`` and ``auth_secret_name``, and reject blank names.

        :param value: The name, or None.
        :returns: The stripped name, or None if it was None.
        :raises ValueError: when the name is blank.
        """
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise ValueError("name fields must not be blank.")
        return value

    @model_validator(mode="after")
    def validate_search_type_constraints(self) -> "SAMVectorsearchSpecConfig":
        """
        Check that the search parameters suit ``search_type``.

        ``score_threshold`` is required for, and only valid with, ``similarity_score_threshold``.
        ``fetch_k`` and ``lambda_mult`` are only valid with ``mmr``, where ``fetch_k`` must be at least ``k``.

        :returns: The config, unchanged.
        :raises ValueError: when a parameter does not suit the search type.
        """
        if self.search_type == VectorsearchSearchType.SIMILARITY_SCORE_THRESHOLD:
            if self.score_threshold is None:
                raise ValueError("score_threshold is required when search_type is similarity_score_threshold.")
        elif self.score_threshold is not None:
            raise ValueError("score_threshold is only valid when search_type is similarity_score_threshold.")

        if self.search_type == VectorsearchSearchType.MMR:
            if self.fetch_k is not None and self.fetch_k < self.k:
                raise ValueError("fetch_k must be greater than or equal to k.")
        else:
            if self.fetch_k is not None:
                raise ValueError("fetch_k is only valid when search_type is mmr.")
            if self.lambda_mult is not None:
                raise ValueError("lambda_mult is only valid when search_type is mmr.")

        return self


class SAMVectorsearchSpec(AbstractSAMOwnedSpecBase):
    """The ``spec`` of a Vectorsearch manifest, whose ``config`` defines the search."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    config: SAMVectorsearchSpecConfig = Field(
        ..., description="The Vectorstore to search, and which of its passages to return."
    )
