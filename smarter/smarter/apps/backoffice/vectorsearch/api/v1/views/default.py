"""
The endpoint that runs a Vectorsearch, ``POST /api/v1/vectorsearches/<id>/vectorsearch/``.

A Vectorsearch is a saved search of one Vectorstore: its search type, ``k``, score threshold, mmr settings and metadata
filter. A run searches the Vectorstore with the request's query and that configuration, and returns the passages that it
found, most similar first, as a :class:`~smarter.apps.backoffice.vectorsearch.contract.models.VectorsearchApiResults`.
The request body is a :class:`~smarter.apps.backoffice.vectorsearch.contract.models.VectorsearchApiRun`, for example:

.. code-block:: json

    {"query": "How many vacation days do I have?", "filter": {"source": "handbook"}}

The user needs read permission on the Vectorsearch. A run is refused when the Vectorsearch is disabled, or when a budget
of the Vectorsearch, the user's profile or their account is used up. Errors are Django REST framework's
``{"detail": ...}``.
"""

from http import HTTPStatus

from django.http import Http404
from pydantic import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from smarter.apps.backoffice.vectorsearch.contract.models import VectorsearchApiRun
from smarter.apps.backoffice.vectorsearch.models import Vectorsearch
from smarter.apps.backoffice.vectorsearch.run import (
    combined_metadata_filter,
    run_vectorsearch,
)
from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
from smarter.apps.backoffice.vectorstore.service import VectorstoreService
from smarter.apps.core.account.api.token_authentication_helpers import (
    SmarterAuthenticatedAPIView,
)
from smarter.apps.core.account.models.budget import SmarterBudgetExceededError
from smarter.common.exceptions import SmarterException
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.VECTORSEARCH_LOGGING])


def error(message: str, status: int = HTTPStatus.BAD_REQUEST) -> Response:
    """
    Return an error response in Django REST framework's format, ``{"detail": ...}``.

    :param message: The error's message.
    :param status: The HTTP status. By default ``400``.
    :returns: The response.
    """
    return Response({"detail": message}, status=status)


class DefaultVectorsearchApiView(SmarterAuthenticatedAPIView):
    """
    Run a Vectorsearch that the user may read.

    Unlike the other views of this api, it is open to any authenticated user, not only superusers.
    """

    service_class = VectorstoreService
    """The class of the service that searches a Vectorstore.

    Tests replace it with one that has a fake backend.
    """

    def get_vectorsearch(self, request: Request, **kwargs) -> Vectorsearch:
        """
        Return the Vectorsearch of the url, if the user may read it.

        :param request: The request, whose user's permissions are checked.
        :param kwargs: The url's arguments: ``hashed_id`` or ``vectorsearch_id``.
        :returns: The Vectorsearch.
        :raises Http404: If it does not exist, or the user may not read it.
        """
        hashed_id = kwargs.get("hashed_id")
        if hashed_id:
            vectorsearch_id = Vectorsearch.id_from_hashed_id(hashed_id)
        else:
            vectorsearch_id = kwargs.get("vectorsearch_id")
        if not vectorsearch_id:
            raise Http404("Vectorsearch not found")
        queryset = Vectorsearch.objects.with_read_permission_for(user=request.user)  # type: ignore[attr-defined]
        queryset = queryset.select_related("vectorstore", "user_profile__account")
        vectorsearch = queryset.filter(pk=vectorsearch_id).first()
        if vectorsearch is None:
            raise Http404("Vectorsearch not found")
        return vectorsearch

    def get_service(self, vectorstore: VectorstoreMeta) -> VectorstoreService:
        """
        Return the service that searches a vectorstore, an instance of :attr:`service_class`.

        :param vectorstore: The vectorstore.
        :returns: Its service.
        """
        return self.service_class(vectorstore)

    @staticmethod
    def metadata_filter(vectorsearch: Vectorsearch, run: VectorsearchApiRun) -> SmarterDictType:
        """
        Return the metadata that every result must match: the request's, combined with the Vectorsearch's own.

        See :func:`~smarter.apps.backoffice.vectorsearch.run.combined_metadata_filter`.

        :param vectorsearch: The Vectorsearch.
        :param run: The request.
        :returns: The combined filter, which may be empty.
        """
        return combined_metadata_filter(vectorsearch, run.filter)

    def post(self, request: Request, *args, **kwargs) -> Response:
        """
        Run the Vectorsearch with the JSON body's ``query``, and optional ``filter``.

        The run itself is :func:`~smarter.apps.backoffice.vectorsearch.run.run_vectorsearch`, which an LLMClient's
        Vectorsearch tools call too.

        :param request: The request.
        :param args: Not used.
        :param kwargs: The url's arguments: ``hashed_id`` or ``vectorsearch_id``.
        :returns: The results; ``400`` if the request is not valid, the Vectorsearch is disabled or the search failed;
            or ``402`` if a budget forbids the run.
        :raises Http404: If the Vectorsearch does not exist, or the user may not read it.
        """
        vectorsearch = self.get_vectorsearch(request, **kwargs)
        data = request.data
        if not isinstance(data, dict):
            data = {}
        try:
            run = VectorsearchApiRun.model_validate(data)
        except ValidationError as e:
            return error(f"The request is not valid: {e.errors(include_url=False)}")
        budget_locators = []
        if self.user_profile is not None:
            budget_locators.append(self.user_profile.record_locator)
        if self.account is not None:
            budget_locators.append(self.account.record_locator)
        try:
            response = run_vectorsearch(
                vectorsearch,
                run.query,
                service=self.get_service(vectorsearch.vectorstore),
                run_filter=run.filter,
                budget_locators=budget_locators,
                sender=self.__class__,
            )
        except SmarterBudgetExceededError as e:
            return error(e.message, HTTPStatus.PAYMENT_REQUIRED)
        except (SmarterException, ValueError, TypeError) as e:
            return error(str(e))
        return Response(response.model_dump(mode="json"))


__all__ = ["DefaultVectorsearchApiView"]
