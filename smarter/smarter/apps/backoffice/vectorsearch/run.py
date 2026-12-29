"""
Run a Vectorsearch: search its Vectorstore with a query, configured by the Vectorsearch.

Both the REST api (:class:`~smarter.apps.backoffice.vectorsearch.api.v1.views.default.DefaultVectorsearchApiView`) and
an LLMClient's Vectorsearch tools (:class:`~smarter.apps.backoffice.vectorsearch.toolkit.VectorsearchToolkit`) call
:func:`run_vectorsearch`, so that both refuse a disabled Vectorsearch, respect its budgets, and return the same results.
"""

from typing import Optional

from smarter.apps.backoffice.vectorstore.contract.models import (
    VectorstoreApiSearchResult,
)
from smarter.apps.backoffice.vectorstore.service import VectorstoreService
from smarter.apps.core.account.models.budget import charge_authorization
from smarter.common.exceptions import SmarterValueError
from smarter.lib.typing import SmarterDictType

from .contract.models import VectorsearchApiResults
from .models import Vectorsearch
from .signals import vectorsearch_called


def combined_metadata_filter(vectorsearch: Vectorsearch, run_filter: Optional[SmarterDictType]) -> SmarterDictType:
    """
    Combine a run's metadata filter with that of the Vectorsearch.

    Where both name the same key, the Vectorsearch's value is used. A caller can thus narrow a Vectorsearch, but never
    widen it.

    :param vectorsearch: The Vectorsearch.
    :param run_filter: The run's own filter, if any.
    :returns: The combined filter, which may be empty.
    """
    combined: SmarterDictType = {}
    if run_filter:
        combined.update(run_filter)
    if isinstance(vectorsearch.metadata_filter, dict):
        combined.update(vectorsearch.metadata_filter)
    return combined


def run_vectorsearch(  # pylint: disable=too-many-arguments
    vectorsearch: Vectorsearch,
    query: str,
    *,
    service: Optional[VectorstoreService] = None,
    run_filter: Optional[SmarterDictType] = None,
    budget_locators: Optional[list[str]] = None,
    sender: object = None,
) -> VectorsearchApiResults:
    """
    Search a Vectorsearch's Vectorstore with a query, and return what it found, most similar first.

    The database is searched with the api key of the Vectorsearch's ``auth_secret``, if it has one, and otherwise with the
    Vectorstore's own.

    :param vectorsearch: The Vectorsearch, whose search type, ``k``, score threshold, mmr settings and metadata filter
        configure the search.
    :param query: The text to find similar passages of.
    :param service: The service that searches the Vectorstore. By default, a
        :class:`~smarter.apps.backoffice.vectorstore.service.VectorstoreService` of the Vectorsearch's Vectorstore.
    :param run_filter: Additional metadata that the results must match. See :func:`combined_metadata_filter`.
    :param budget_locators: The record locators whose budgets must allow the run, besides the Vectorsearch's own, e.g.
        the user's profile and account.
    :param sender: The sender of the ``vectorsearch_called`` signal. By default, this function.
    :returns: The Vectorsearch's name, its Vectorstore's name and the results.
    :raises SmarterValueError: If the Vectorsearch is disabled, or the query is empty.
    :raises smarter.apps.core.account.models.budget.SmarterBudgetExceededError: If a budget forbids the run.
    :raises smarter.common.exceptions.SmarterException: If the search fails, e.g. the Vectorstore isn't ready.
    """
    if not vectorsearch.is_enabled:
        raise SmarterValueError(f"Vectorsearch {vectorsearch.name} is disabled.")
    if not query or not query.strip():
        raise SmarterValueError("A search requires a query.")
    locators = [vectorsearch.record_locator]
    locators.extend(budget_locators or [])
    charge_authorization(locators, run_vectorsearch.__name__)
    vectorsearch_called.send(sender=sender or run_vectorsearch, vectorsearch=vectorsearch)
    vectorstore = vectorsearch.vectorstore
    if service is None:
        service = VectorstoreService(vectorstore)
    service.use_auth_secret(vectorsearch.auth_secret)
    metadata_filter = combined_metadata_filter(vectorsearch, run_filter)
    results = service.search(
        query=query,
        k=vectorsearch.k,
        search_type=vectorsearch.search_type,
        score_threshold=vectorsearch.score_threshold,
        fetch_k=vectorsearch.fetch_k,
        lambda_mult=vectorsearch.lambda_mult,
        metadata_filter=metadata_filter or None,
    )
    found = []
    for result in results:
        found.append(VectorstoreApiSearchResult.from_result(result))
    response = VectorsearchApiResults(vectorsearch=vectorsearch.name, vectorstore=vectorstore.name, results=found)
    return response


__all__ = ["combined_metadata_filter", "run_vectorsearch"]
