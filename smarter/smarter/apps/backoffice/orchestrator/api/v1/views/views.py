# pylint: disable=W0718,W0613
"""
The views of the Orchestrators' REST api, ``/api/v1/orchestrators/``.

:class:`OrchestratorListView` and :class:`OrchestratorView` list, read, create, change and delete Orchestrators, for
superusers. :class:`OrchestrationRunsView` and :class:`OrchestrationRunView` start and read runs (ADR-037), for any
authenticated user who may read the Orchestrator. The responses are the Pydantic models of
:mod:`smarter.apps.backoffice.orchestrator.contract.models`.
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
from pydantic import ValidationError as PydanticValidationError
from rest_framework.exceptions import (
    APIException,
    NotFound,
    ParseError,
    PermissionDenied,
)
from rest_framework.request import Request
from rest_framework.response import Response

from smarter.apps.backoffice.orchestrator.contract.models import (
    OrchestratorApiOrchestrator,
    OrchestratorApiRun,
    OrchestratorApiRunRequest,
)
from smarter.apps.backoffice.orchestrator.models import (
    OrchestrationRun,
    Orchestrator,
)
from smarter.apps.backoffice.orchestrator.runtime import OrchestrationRefusedError
from smarter.apps.backoffice.orchestrator.serializers import (
    OrchestratorSerializer,
)
from smarter.apps.backoffice.orchestrator.tasks.queue import (
    queue_execute_orchestration_run,
)
from smarter.apps.core.account.api.token_authentication_helpers import (
    SmarterAdminAPIView,
    SmarterAdminListAPIView,
    SmarterAuthenticatedAPIView,
)
from smarter.apps.core.account.models import User, UserProfile, get_resolved_user
from smarter.apps.core.account.views.shortcuts import get_visible_or_404
from smarter.apps.core.platform.api.contract import ContractListMixin
from smarter.lib import logging
from smarter.lib.django.http.client_errors import (
    CLIENT_ERROR_TYPES,
    REQUEST_DATA_ERROR_TYPES,
    client_error_message,
)
from smarter.lib.django.models import assign_editable_fields
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import required

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ORCHESTRATOR])


###############################################################################
# base views
###############################################################################
class ViewBase(SmarterAdminAPIView):
    """
    Base class of the views of one Orchestrator, which only superusers may use.

    ``SmarterRequestMixin`` sets the user, the user profile and the account from the request.
    """


class ListViewBase(SmarterAdminListAPIView):
    """
    Base class of the views that list Orchestrators, which only superusers may use.

    ``SmarterRequestMixin`` sets the user, the user profile and the account from the request.
    """


###############################################################################
# Orchestrator views
###############################################################################


class OrchestratorView(ViewBase):
    """
    Read, create, change or delete an Orchestrator.

    ``GET`` returns an :class:`~smarter.apps.backoffice.orchestrator.contract.models.OrchestratorApiOrchestrator`.
    ``POST`` creates an Orchestrator, ``PATCH`` changes one, and ``DELETE`` deletes one; each answers with a redirect.
    """

    serializer_class = OrchestratorSerializer
    orchestrator: Optional[Orchestrator] = None
    hashed_id: Optional[str] = None
    orchestrator_id: Optional[int] = None

    def get_queryset(self, *args, **kwargs):
        """
        Return the queryset of the one Orchestrator that the request names.

        :returns: A queryset holding :attr:`orchestrator`.
        """
        orchestrator = required(self.orchestrator, "orchestrator")
        return Orchestrator.objects.filter(id=orchestrator.id)

    def dispatch(self, request: HttpRequest, *args, **kwargs):
        """
        Remove ``hashed_id`` from the url kwargs, for :meth:`initial`, then dispatch the request.

        :param request: The request.
        :returns: The response.
        """
        self.hashed_id = kwargs.pop("hashed_id", None)
        return super().dispatch(request, *args, **kwargs)

    def initial(self, request: Request, *args, **kwargs):
        """
        Find the Orchestrator, after DRF has authenticated the request, and before the handler runs.

        The view's user, user profile and account become those of the Orchestrator's owner.

        :param request: The request.
        :param args: The url's positional arguments.
        :param kwargs: The url's keyword arguments, of which ``orchestrator_id`` is the Orchestrator's primary key.
        :raises Http404: If there is no such Orchestrator, or the user may not read it.
        """
        super().initial(request, *args, **kwargs)
        if self.hashed_id:
            self.orchestrator_id = Orchestrator.id_from_hashed_id(self.hashed_id)
        else:
            self.orchestrator_id = kwargs.get("orchestrator_id")

        if self.orchestrator_id:
            self.orchestrator = get_visible_or_404(Orchestrator, request.user, pk=self.orchestrator_id)
            if self.orchestrator.user_profile and self._user_profile != self.orchestrator.user_profile:
                self._user_profile = self.orchestrator.user_profile
                self._account = self.orchestrator.user_profile.account
                self._user = self.orchestrator.user_profile.user
                logger.debug(
                    "reinitializing user, account, and user_profile from orchestrator.user_profile: %s",
                    self.orchestrator.user_profile,
                )
            logger.debug("%s %s", self.orchestrator, self.user_profile)

    def get(self, request: Request, orchestrator_id: Optional[int] = None):
        """
        Return the Orchestrator, serialized as a :class:`OrchestratorApiOrchestrator`.

        :param request: The request.
        :param orchestrator_id: The Orchestrator's id, from the url; :meth:`initial` has already found it.
        :returns: The Orchestrator, with ``200``.
        :raises NotFound: when the request names no Orchestrator.
        """
        if self.orchestrator:
            return Response(
                OrchestratorApiOrchestrator.from_model(self.orchestrator, request.user).model_dump(mode="json"),
                status=HTTPStatus.OK,
            )
        raise NotFound("Orchestrator not found")

    def post(self, request: Request, *args, **kwargs):
        """
        Create an Orchestrator from the request body's fields, then redirect to it.

        :param request: The request, whose JSON body holds the Orchestrator's fields.
        :returns: A redirect to the new Orchestrator's url; ``400`` if the body is not valid; or ``500`` for an unexpected
            error.
        """
        try:
            data = request.data
            if not isinstance(data, dict):
                raise TypeError(f"Expected a JSON dict in request body but received {type(data)}")
            with transaction.atomic():
                orchestrator = Orchestrator.objects.create(**data)
                # an invalid Orchestrator raises a ValidationError, which rolls back its creation.
                orchestrator.full_clean()
        except REQUEST_DATA_ERROR_TYPES as e:
            message = client_error_message(e, "The request data is not valid.")
            return JsonResponse({"error": "Invalid request data", "exception": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("failed", exc_info=True)
            return JsonResponse(
                {"error": "An unknown error occurred while creating the Orchestrator."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )
        return HttpResponseRedirect(request.path_info + str(orchestrator.id) + "/")  # type: ignore[return-value]

    def patch(self, request: Request, *args, orchestrator_id: Optional[int] = None, **kwargs):
        """
        Change the Orchestrator's fields to those in the request body, then redirect to it.

        Keys that are not editable fields are ignored: see :func:`~smarter.lib.django.models.assign_editable_fields`.
        The Orchestrator is validated before it is saved, e.g. its strategy must exist.

        :param request: The request, whose JSON body holds the new values.
        :param orchestrator_id: The Orchestrator's id, from the url; :meth:`initial` has already found it.
        :returns: A redirect to the request's url; ``404`` if there is no Orchestrator; ``400`` if the body is
            not a dict or the Orchestrator does not validate; ``500`` if saving fails.
        """
        orchestrator: Optional[Orchestrator] = None

        orchestrator = self.orchestrator
        if not orchestrator:
            return HttpResponseNotFound("Orchestrator not found")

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
            assign_editable_fields(orchestrator, request_data)
            orchestrator.full_clean()
            orchestrator.save()
        except REQUEST_DATA_ERROR_TYPES as e:
            message = client_error_message(e, "The request data is not valid.")
            return JsonResponse({"error": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("failed", exc_info=True)
            return JsonResponse(
                {"error": "An unknown error occurred while updating the Orchestrator."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )

        return HttpResponseRedirect(request.path_info)

    def delete(self, request: Request, *args, orchestrator_id: Optional[int] = None, **kwargs):
        """
        Delete the Orchestrator, then redirect to the parent url.

        A superuser may delete any Orchestrator by its id; other users delete the Orchestrator that :meth:`initial`
        found.

        :param request: The request.
        :param orchestrator_id: The Orchestrator's id, from the url.
        :returns: A redirect to the url two levels up, or ``500`` if deleting fails.
        """
        orchestrator: Optional[Orchestrator]
        if orchestrator_id and self.is_superuser():
            orchestrator = get_object_or_404(Orchestrator, pk=orchestrator_id)
        else:
            orchestrator = self.orchestrator

        try:
            if orchestrator:
                orchestrator.delete()
        except CLIENT_ERROR_TYPES as e:
            logger.warning("refused: %s", e)
            message = client_error_message(e, "The resource could not be deleted.")
            return JsonResponse({"error": message}, status=HTTPStatus.BAD_REQUEST)
        # pylint: disable=broad-except
        except Exception:
            logger.error("failed", exc_info=True)
            return JsonResponse(
                {"error": "An unknown error occurred while deleting the Orchestrator."},
                status=HTTPStatus.INTERNAL_SERVER_ERROR,
            )

        plugins_path = request.path_info.rsplit("/", 2)[0]
        return HttpResponseRedirect(plugins_path)


class OrchestratorListView(ContractListMixin, ListViewBase):
    """
    List the Orchestrators that the user may read, ordered by name.

    Each is an :class:`~smarter.apps.backoffice.orchestrator.contract.models.OrchestratorApiOrchestrator`.
    """

    serializer_class = OrchestratorSerializer
    contract_model = OrchestratorApiOrchestrator

    def item(self, row):
        """
        Return an Orchestrator as the response has it.

        :param row: The Orchestrator.
        :returns: The contract's model as JSON, whose ``can_delete`` is that of the user who sent the request.
        """
        return OrchestratorApiOrchestrator.from_model(row, self.request.user).model_dump(mode="json")

    orchestrators: Optional[QuerySet[Orchestrator]]

    def dispatch(self, request: HttpRequest, *args, **kwargs):
        """
        Dispatch the request, then set :attr:`orchestrators` to the Orchestrators the user may read, unless it failed.

        :param request: The request.
        :returns: The response.
        """
        response = super().dispatch(request, *args, **kwargs)
        if response.status_code > 299:
            return response
        self.orchestrators = Orchestrator.objects.with_read_permission_for(user=request.user)  # type: ignore[assignment]
        return response

    def get_queryset(self, *args, **kwargs):
        """
        Return the Orchestrators that the user may read, ordered by name.

        :returns: The queryset, with its owners and tags fetched.
        """
        return (
            Orchestrator.objects.with_read_permission_for(user=self.user)  # type: ignore[return-value]
            .select_related("user_profile__user", "user_profile__account")
            .prefetch_related("tags")
            .order_by("name")
        )


###############################################################################
# Run views (ADR-037)
###############################################################################
class OrchestrationRunRefusedError(APIException):
    """
    Raised when a run may not start, e.g. because its strategy can't run yet.

    DRF answers with ``400`` and the reason.
    """

    status_code = HTTPStatus.BAD_REQUEST
    default_code = "run_refused"


def readable_orchestrator(user: User, hashed_id: Optional[str], orchestrator_id: Optional[int]) -> Orchestrator:
    """
    Return the Orchestrator that a run url names, if the user may read it.

    :param user: The request's user.
    :param hashed_id: The Orchestrator's hashed id, from the url, if it names it so.
    :param orchestrator_id: Its id, from the url, otherwise.
    :returns: The Orchestrator.
    :raises NotFound: If there is none, or the user may not read it.
    """
    if hashed_id:
        orchestrator_id = Orchestrator.id_from_hashed_id(hashed_id)
    orchestrators = Orchestrator.objects.with_read_permission_for(user=user)  # type: ignore[attr-defined]
    orchestrator = orchestrators.filter(pk=orchestrator_id).first()
    if orchestrator is None:
        raise NotFound("Orchestrator not found")
    return orchestrator


def request_user(request: Request) -> User:
    """
    Return the request's user, whom DRF has authenticated.

    :param request: The request.
    :returns: The user.
    :raises NotFound: If the request has no user, which authentication doesn't let through.
    """
    user = get_resolved_user(request.user)
    if not isinstance(user, User):
        raise NotFound("Orchestrator not found")
    return user


def runner_profile(user: User, orchestrator: Orchestrator, current: Optional[UserProfile]) -> UserProfile:
    """
    Return the profile that a run records as its starter: the user's in the Orchestrator's account, if they have one.

    :param user: The request's user.
    :param orchestrator: The Orchestrator.
    :param current: The request's user profile, for a user who reads the Orchestrator from another account.
    :returns: The profile.
    :raises NotFound: If the user has no profile at all.
    """
    in_account = UserProfile.objects.filter(user=user, account_id=orchestrator.user_profile.account_id).first()  # type: ignore[union-attr]
    if in_account is not None:
        return in_account
    if current is None:
        raise NotFound("Orchestrator not found")
    return current


RECENT_RUNS = 20
"""How many runs ``GET .../runs/`` lists: the newest."""


def readable_runs(user: User, orchestrator: Orchestrator):
    """
    Return the runs of the Orchestrator that the user may read: those they started, or every one for a superuser.

    A run's result holds what the user who started it may read in other accounts, so nobody else may read it.

    :param user: The request's user.
    :param orchestrator: The Orchestrator.
    :returns: The runs, newest first.
    """
    runs = OrchestrationRun.objects.filter(orchestrator=orchestrator).select_related(
        "started_by__user", "started_by__account"
    )
    if not user.is_superuser:
        runs = runs.filter(started_by__user=user)
    return runs.order_by("-created_at", "-pk")


class OrchestrationRunsView(SmarterAuthenticatedAPIView):
    r"""
    List the runs of an Orchestrator, or start one, at ``/api/v1/orchestrators/<hashed_id>/runs/``.

    ``GET`` returns the newest runs that the user started. ``POST`` with an objective records a run, queues it, and
    answers ``202`` with the ``pending`` run, which a Celery task executes: see
    :mod:`smarter.apps.backoffice.orchestrator.runtime`.

    .. code-block:: console

        curl -X POST -H "Authorization: Token $SMARTER_API_KEY" -H "Content-Type: application/json" \
            -d '{"objective": "Prepare the board pack for Q4 2025."}' \
            https://platform.example.com/api/v1/orchestrators/<hashed_id>/runs/
    """

    def get(self, request: Request, hashed_id: Optional[str] = None, orchestrator_id: Optional[int] = None):
        """
        List the newest runs of the Orchestrator that the user started, or every user's for a superuser.

        :param request: The request.
        :param hashed_id: The Orchestrator's hashed id, from the url.
        :param orchestrator_id: Its id, from the url.
        :returns: Up to :data:`RECENT_RUNS` runs, each an :class:`OrchestratorApiRun`, newest first.
        :raises NotFound: If the user may not read the Orchestrator.
        """
        user = request_user(request)
        orchestrator = readable_orchestrator(user, hashed_id, orchestrator_id)
        runs = readable_runs(user, orchestrator)[:RECENT_RUNS]
        data = [OrchestratorApiRun.from_model(run).model_dump(mode="json") for run in runs]
        return Response(data)

    def post(self, request: Request, hashed_id: Optional[str] = None, orchestrator_id: Optional[int] = None):
        """
        Start a run.

        :param request: The request, whose body is an :class:`OrchestratorApiRunRequest`.
        :param hashed_id: The Orchestrator's hashed id, from the url.
        :param orchestrator_id: Its id, from the url.
        :returns: The run, an :class:`OrchestratorApiRun`, with ``202``.
        :raises NotFound: If the user may not read the Orchestrator.
        :raises ParseError: If the body isn't an objective.
        :raises PermissionDenied: If the user may not use every LLMClient of the Orchestrator.
        :raises OrchestrationRunRefusedError: If the run may not start, e.g. its strategy can't run yet.
        """
        user = request_user(request)
        orchestrator = readable_orchestrator(user, hashed_id, orchestrator_id)
        try:
            body = OrchestratorApiRunRequest.model_validate(request.data)
        except PydanticValidationError as e:
            raise ParseError("The body must be a JSON object with an objective.") from e
        user_profile = runner_profile(user, orchestrator, self.user_profile)  # type: ignore[arg-type]
        try:
            run = queue_execute_orchestration_run(orchestrator, user_profile, body.objective)
        except OrchestrationRefusedError as e:
            if e.status == HTTPStatus.FORBIDDEN:
                raise PermissionDenied(str(e)) from e
            raise OrchestrationRunRefusedError(str(e)) from e
        data = OrchestratorApiRun.from_model(run).model_dump(mode="json")
        return Response(data, status=HTTPStatus.ACCEPTED)


class OrchestrationRunView(SmarterAuthenticatedAPIView):
    """
    A run of an Orchestrator: ``GET /api/v1/orchestrators/<hashed_id>/runs/<run_id>/``.

    Only the user who started it, or a superuser, may read it: its result may hold what that user may read in other
    accounts.
    """

    def get(
        self, request: Request, run_id: int, hashed_id: Optional[str] = None, orchestrator_id: Optional[int] = None
    ):
        """
        Return the run, with its steps.

        :param request: The request.
        :param run_id: The run's id, from the url.
        :param hashed_id: The Orchestrator's hashed id, from the url.
        :param orchestrator_id: Its id, from the url.
        :returns: The run, an :class:`OrchestratorApiRun`.
        :raises NotFound: If there is no such run of the Orchestrator, or the user didn't start it.
        """
        user = request_user(request)
        orchestrator = readable_orchestrator(user, hashed_id, orchestrator_id)
        run = readable_runs(user, orchestrator).filter(pk=run_id).first()
        if run is None:
            raise NotFound("Run not found")
        data = OrchestratorApiRun.from_model(run).model_dump(mode="json")
        return Response(data)
