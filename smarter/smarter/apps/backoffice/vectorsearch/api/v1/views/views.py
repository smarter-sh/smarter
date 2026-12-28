# pylint: disable=W0718,W0613
"""
The views of the Vectorsearches' REST api, ``/api/v1/vectorsearches/``, for superusers.

:class:`VectorsearchListView` lists the Vectorsearches, and :class:`VectorsearchView` reads, creates, changes and
deletes one. The responses are the Pydantic models of :mod:`smarter.apps.backoffice.vectorsearch.contract.models`.
"""

from http import HTTPStatus
from typing import Optional

from django.db import transaction
from django.db.models import QuerySet
from django.http import (
    HttpRequest,
    HttpResponseNotFound,
    HttpResponseRedirect,
    JsonResponse,
)
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import NotFound
from rest_framework.request import Request
from rest_framework.response import Response

from smarter.apps.backoffice.vectorsearch.contract.models import (
    VectorsearchApiVectorsearch,
)
from smarter.apps.backoffice.vectorsearch.manifest.brokers.vectorsearch import (
    SAMVectorsearchBroker,
)
from smarter.apps.backoffice.vectorsearch.models import (
    Vectorsearch,
)
from smarter.apps.backoffice.vectorsearch.serializers import (
    VectorsearchSerializer,
)
from smarter.apps.core.account.api.token_authentication_helpers import (
    SmarterAdminAPIView,
    SmarterAdminListAPIView,
)
from smarter.apps.core.account.views.shortcuts import get_visible_or_404
from smarter.apps.core.platform.api.contract import ContractListMixin
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.http.client_errors import (
    CLIENT_ERROR_TYPES,
    REQUEST_DATA_ERROR_TYPES,
    client_error_message,
)
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import required

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.VECTORSEARCH_LOGGING])


def set_fields(vectorsearch: Vectorsearch, data: dict) -> None:
    """
    Set a Vectorsearch's fields to the values in a request body.

    Only the model's editable fields are set, by their name or, for a foreign key, by their column too, e.g.
    ``vectorstore_id``. Any other key is ignored, including the primary key.

    :param vectorsearch: The Vectorsearch, which is not saved.
    :param data: The values, keyed by field name.
    """
    editable = set()
    for field in Vectorsearch._meta.concrete_fields:
        if field.editable and not field.primary_key:
            editable.add(field.name)
            editable.add(field.attname)
    for key, value in data.items():
        if key in editable:
            setattr(vectorsearch, key, value)


###############################################################################
# base views
###############################################################################
class ViewBase(SmarterAdminAPIView):
    """Base class of the view of one Vectorsearch, which only superusers may use."""

    # SmarterRequestMixin sets user, user_profile and account from the request,
    # which are immutable once set.


class ListViewBase(SmarterAdminListAPIView):
    """Base class of the list of Vectorsearches, which only superusers may use."""

    # SmarterRequestMixin sets user, user_profile and account from the request,
    # which are immutable once set.


###############################################################################
# Vectorsearch views
###############################################################################


class VectorsearchView(ViewBase):
    """
    Read, create, change or delete a Vectorsearch.

    ``GET`` returns a :class:`~smarter.apps.backoffice.vectorsearch.contract.models.VectorsearchApiVectorsearch`. The
    other methods redirect.
    """

    serializer_class = VectorsearchSerializer
    vectorsearch: Optional[Vectorsearch] = None
    """The Vectorsearch that the url names, which :meth:`initial` finds."""

    hashed_id: Optional[str] = None
    """The Vectorsearch's hashed id, if the url has it."""

    vectorsearch_id: Optional[int] = None
    """The Vectorsearch's primary key, from the url or its hashed id."""

    def get_queryset(self, *args, **kwargs):
        """
        Return a queryset of the one Vectorsearch that the url names.

        :param args: Not used.
        :param kwargs: Not used.
        :returns: The queryset.
        """
        vectorsearch = required(self.vectorsearch, "vectorsearch")
        return Vectorsearch.objects.filter(id=vectorsearch.id)

    def dispatch(self, request: HttpRequest, *args, **kwargs):
        """
        Remove ``hashed_id`` from the url's arguments, for :meth:`initial`, then dispatch the request.

        :param request: The request.
        :param args: The url's positional arguments.
        :param kwargs: The url's keyword arguments: ``hashed_id`` or ``vectorsearch_id``.
        :returns: The response.
        """
        self.hashed_id = kwargs.pop("hashed_id", None)
        return super().dispatch(request, *args, **kwargs)

    def initial(self, request: Request, *args, **kwargs):
        """
        Find the Vectorsearch that the url names, after the request is authenticated and before its handler runs.

        If the Vectorsearch belongs to another user, the view's user, user profile and account become its owner's.

        :param request: The request.
        :param args: The url's positional arguments.
        :param kwargs: The url's keyword arguments: ``vectorsearch_id``, if the url has it.
        :raises Http404: If there is no such Vectorsearch.
        """
        super().initial(request, *args, **kwargs)
        if self.hashed_id:
            self.vectorsearch_id = Vectorsearch.id_from_hashed_id(self.hashed_id)
        else:
            self.vectorsearch_id = kwargs.get("vectorsearch_id")

        if self.vectorsearch_id:
            self.vectorsearch = get_visible_or_404(Vectorsearch, request.user, pk=self.vectorsearch_id)
            if self.vectorsearch.user_profile and self._user_profile != self.vectorsearch.user_profile:
                self._user_profile = self.vectorsearch.user_profile
                self._account = self.vectorsearch.user_profile.account
                self._user = self.vectorsearch.user_profile.user
                logger.debug(
                    "reinitializing user, account, and user_profile from vectorsearch.user_profile: %s",
                    self.vectorsearch.user_profile,
                )
            logger.debug("%s %s", self.vectorsearch, self.user_profile)

    def get(self, request: Request, vectorsearch_id: Optional[int] = None):
        """
        Return the Vectorsearch.

        :param request: The request.
        :param vectorsearch_id: The Vectorsearch's id, from the url. :meth:`initial` has already found it.
        :returns: The Vectorsearch.
        :raises NotFound: If the url names no Vectorsearch.
        """
        if self.vectorsearch:
            return Response(
                VectorsearchApiVectorsearch.from_model(self.vectorsearch, request.user).model_dump(mode="json"),
                status=HTTPStatus.OK,
            )
        raise NotFound("Vectorsearch not found")

    def post(self, request: Request, *args, **kwargs):
        """
        Create a Vectorsearch from the fields in the request body, then redirect to it.

        :param request: The request, whose JSON body holds the Vectorsearch's fields.
        :param args: Not used.
        :param kwargs: Not used.
        :returns: A redirect to the new Vectorsearch; ``400`` if the body is not valid; or ``500`` for an unexpected
            error.
        """
        try:
            data = request.data
            if not isinstance(data, dict):
                raise TypeError(f"Expected a JSON dict in request body but received {type(data)}")
            with transaction.atomic():
                vectorsearch = Vectorsearch.objects.create(**data)
                # an invalid Vectorsearch raises a ValidationError, which rolls back its creation.
                vectorsearch.full_clean()
        except REQUEST_DATA_ERROR_TYPES as e:
            message = client_error_message(e, "The request data is not valid.")
            return JsonResponse({"error": "Invalid request data", "exception": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("failed", exc_info=True)
            return JsonResponse(
                {"error": "An unknown error occurred while creating the Vectorsearch."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )
        return HttpResponseRedirect(request.path_info + str(vectorsearch.id) + "/")  # type: ignore[return-value]

    def patch(self, request: Request, *args, vectorsearch_id: Optional[int] = None, **kwargs):
        """
        Change the Vectorsearch's fields to those in the request body, then redirect to it.

        Keys that are not editable fields are ignored: see :func:`set_fields`. The Vectorsearch is validated before it is
        saved, as it is when a manifest is applied.

        :param request: The request, whose JSON body holds the new values.
        :param args: Not used.
        :param vectorsearch_id: The Vectorsearch's id, from the url. :meth:`initial` has already found it.
        :param kwargs: Not used.
        :returns: A redirect to the request's url; ``404`` if there is no Vectorsearch; ``400`` if the body is not
            valid; or ``500`` for an unexpected error.
        """
        vectorsearch: Optional[Vectorsearch] = None

        vectorsearch = self.vectorsearch
        if not vectorsearch:
            return HttpResponseNotFound("Vectorsearch not found")

        # parsing the body, and saving its values, both handle the client's data.
        try:
            request_data = request.data
            if not isinstance(request_data, dict):
                return JsonResponse(
                    {
                        "error": f"Invalid request data. Expected a JSON dict in request body but received {type(request_data)}"
                    },
                    status=HTTPStatus.BAD_REQUEST,
                )
            set_fields(vectorsearch, request_data)
            vectorsearch.full_clean()
            vectorsearch.save()
        except REQUEST_DATA_ERROR_TYPES as e:
            message = client_error_message(e, "The request data is not valid.")
            return JsonResponse({"error": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("failed", exc_info=True)
            return JsonResponse(
                {"error": "An unknown error occurred while updating the Vectorsearch."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )

        return HttpResponseRedirect(request.path_info)

    def delete(self, request: Request, *args, vectorsearch_id: Optional[int] = None, **kwargs):
        """
        Delete the Vectorsearch, unless an LLMClient uses it, then redirect to the parent url.

        :param request: The request.
        :param args: Not used.
        :param vectorsearch_id: The Vectorsearch's id, if the url has it.
        :param kwargs: Not used.
        :returns: A redirect to the parent url; ``400`` if the Vectorsearch can't be deleted; or ``500`` for an
            unexpected error.
        :raises Http404: If there is no such Vectorsearch.
        """
        vectorsearch: Optional[Vectorsearch]
        if vectorsearch_id and self.is_superuser():
            vectorsearch = get_object_or_404(Vectorsearch, pk=vectorsearch_id)
        else:
            vectorsearch = self.vectorsearch

        try:
            if vectorsearch:
                if SAMVectorsearchBroker.has_dependents(vectorsearch):
                    raise SmarterValueError(
                        f"Vectorsearch {vectorsearch.name} is used by LLMClients. Remove it from their manifests first."
                    )
                vectorsearch.delete()
        except CLIENT_ERROR_TYPES as e:
            logger.warning("refused: %s", e)
            message = client_error_message(e, "The resource could not be deleted.")
            return JsonResponse({"error": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("failed", exc_info=True)
            return JsonResponse(
                {"error": "An unknown error occurred while deleting the Vectorsearch."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )

        plugins_path = request.path_info.rsplit("/", 2)[0]
        return HttpResponseRedirect(plugins_path)


class VectorsearchListView(ContractListMixin, ListViewBase):
    """
    List the Vectorsearches, in order of name.

    Each is a :class:`~smarter.apps.backoffice.vectorsearch.contract.models.VectorsearchApiVectorsearch`.
    """

    serializer_class = VectorsearchSerializer
    contract_model = VectorsearchApiVectorsearch

    def item(self, row):
        """
        Return the JSON of a Vectorsearch, whose ``canDelete`` is computed for the requesting user.

        :param row: The Vectorsearch.
        :returns: A dumped :class:`~smarter.apps.backoffice.vectorsearch.contract.models.VectorsearchApiVectorsearch`.
        """
        return VectorsearchApiVectorsearch.from_model(row, self.request.user).model_dump(mode="json")

    vectorsearchs: Optional[QuerySet[Vectorsearch]]
    """The Vectorsearches that the user may read, which :meth:`dispatch` sets."""

    def dispatch(self, request: HttpRequest, *args, **kwargs):
        """
        Dispatch the request, then set :attr:`vectorsearchs`, unless the request failed.

        :param request: The request.
        :param args: The url's positional arguments.
        :param kwargs: The url's keyword arguments.
        :returns: The response.
        """
        response = super().dispatch(request, *args, **kwargs)
        if response.status_code > 299:
            return response
        self.vectorsearchs = Vectorsearch.objects.with_read_permission_for(user=request.user)  # type: ignore[assignment]
        return response

    def get_queryset(self, *args, **kwargs):
        """
        Return the Vectorsearches that the user may read, in order of name.

        :param args: Not used.
        :param kwargs: Not used.
        :returns: The Vectorsearches, with their owners and tags fetched.
        """
        return (
            Vectorsearch.objects.with_read_permission_for(user=self.user)  # type: ignore[return-value]
            .select_related("user_profile__user", "user_profile__account")
            .prefetch_related("tags")
            .order_by("name")
        )
