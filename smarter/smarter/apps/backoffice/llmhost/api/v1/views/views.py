# pylint: disable=W0718,W0613
"""
The views of the LLMHost REST api, mounted at ``/api/v1/llmhosts/``.

LLMHosts are created and updated by applying manifests, with ``smarter apply``, so these views do not create or update
them:

- ``GET llmhosts/``: the LLMHosts that the user may read.
- ``GET llmhosts/report/``: a summary of the user's LLMHosts: status, GPUs and cost.
- ``GET llmhosts/discover/?q=&task=&catalog=``: search a model catalog, e.g. huggingface or builtin.
- ``GET llmhosts/discover/manifest/?repository=&catalog=&engine=``: draft a manifest for a model.
- ``GET llmhosts/<hashed_id>/``: an LLMHost that the user may read.
- ``DELETE llmhosts/<hashed_id>/``: destroy and delete an LLMHost that the user owns.
- ``GET llmhosts/<hashed_id>/status/``: check an LLMHost's status, now.
- ``GET llmhosts/<hashed_id>/logs/?tail=``: the inference server's recent logs.
- ``GET llmhosts/<hashed_id>/plan/``: the Kubernetes resources that deploy would apply, without secrets.
- ``POST llmhosts/<hashed_id>/deploy/`` and ``POST llmhosts/<hashed_id>/undeploy/``.

The responses are built from the models of :mod:`smarter.apps.backoffice.llmhost.contract.models`, which the Smarter
api's OpenAPI document publishes. Errors are Django REST framework's ``{"detail": ...}``.
"""

from http import HTTPStatus

from django.db.models import QuerySet
from django.http import Http404
from rest_framework.request import Request
from rest_framework.response import Response

from smarter.apps.backoffice.llmhost.caching import (
    invalidate_all_cached_llmhosts_for_user_profile,
)
from smarter.apps.backoffice.llmhost.contract.models import (
    LLMHostApiCatalogModel,
    LLMHostApiDiscovery,
    LLMHostApiDraftManifest,
    LLMHostApiLLMHost,
    LLMHostApiLogs,
    LLMHostApiObservation,
    LLMHostApiPlan,
    LLMHostApiStatus,
    LLMHostApiUndeployed,
)
from smarter.apps.backoffice.llmhost.models import LLMHost
from smarter.apps.backoffice.llmhost.serializers import LLMHostSerializer
from smarter.apps.backoffice.llmhost.services import LLMHostService, LLMHostServiceError
from smarter.apps.backoffice.llmhost.services.exceptions import (
    LLMHOST_UNAVAILABLE_ERRORS,
)
from smarter.apps.backoffice.llmhost.tasks import (
    queue_delete,
    queue_destroy,
    queue_launch,
)
from smarter.apps.core.account.api.token_authentication_helpers import (
    SmarterAuthenticatedAPIView,
    SmarterAuthenticatedListAPIView,
)
from smarter.apps.core.platform.api.contract import ContractListMixin
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.LLM_HOST_LOGGING])

MAX_DISCOVERY_RESULTS = 50
"""The most models that a search of a catalog returns."""


def error(message: str, status: int = HTTPStatus.BAD_REQUEST) -> Response:
    """
    Return an error response: Django REST framework's ``{"detail": ...}``, as every error of the REST api.

    :param message: The error's detail.
    :param status: The HTTP status.
    :returns: The response.
    """
    return Response({"detail": message}, status=status)


def service_error(e: LLMHostServiceError) -> Response:
    """
    Return an error response: 503 if the cluster or a catalog is unavailable, else 400.

    :param e: The service's error.
    :returns: The response, whose detail is the error's message.
    """
    status = HTTPStatus.BAD_REQUEST
    if isinstance(e, LLMHOST_UNAVAILABLE_ERRORS):
        status = HTTPStatus.SERVICE_UNAVAILABLE
    return error(str(e), status)


def host_status(llmhost: LLMHost, observation, status: int = HTTPStatus.OK) -> Response:
    """
    Return the response of a status check or a deployment: the observation, with the LLMHost's name.

    :param llmhost: The LLMHost.
    :param observation: Its :class:`~smarter.apps.backoffice.llmhost.services.observability.LLMHostObservation`.
    :param status: The HTTP status.
    :returns: The response.
    """
    api_observation = LLMHostApiObservation.from_observation(observation)
    response = LLMHostApiStatus(llmhost=llmhost.name, **api_observation.model_dump())
    return Response(response.model_dump(mode="json"), status=status)


class LLMHostViewBase(SmarterAuthenticatedAPIView):
    """
    Base class for views of one LLMHost, identified by ``hashed_id`` or ``llmhost_id``.

    :meth:`get_llmhost` returns the LLMHost only if the user may read it, or, with
    ``owner=True``, only if the user owns it. Otherwise it raises :class:`~django.http.Http404`,
    so that the LLMHosts of other accounts are not disclosed.
    """

    service_class = LLMHostService

    def get_llmhost(self, request: Request, owner: bool = False, **kwargs) -> LLMHost:
        """
        Return the LLMHost in the URL, if the user may read it, or own it.

        :param request: The request.
        :param owner: Whether the user must own the LLMHost, rather than only read it.
        :param kwargs: The URL's kwargs: ``hashed_id``, or ``llmhost_id``.
        :returns: The LLMHost.
        :raises Http404: if the URL names no LLMHost, or one that the user may not read, or own.
        """
        hashed_id = kwargs.get("hashed_id")
        if hashed_id:
            llmhost_id = LLMHost.id_from_hashed_id(hashed_id)
        else:
            llmhost_id = kwargs.get("llmhost_id")
        if not llmhost_id:
            raise Http404("LLMHost not found")
        if owner:
            queryset = LLMHost.objects.with_ownership_permission_for(user=request.user)  # type: ignore[attr-defined]
        else:
            queryset = LLMHost.objects.with_read_permission_for(user=request.user)  # type: ignore[attr-defined]
        queryset = queryset.select_related("user_profile__user", "user_profile__account")
        llmhost = queryset.filter(pk=llmhost_id).first()
        if llmhost is None:
            raise Http404("LLMHost not found")
        return llmhost

    def get_service(self) -> LLMHostService:
        """
        Return a new instance of :attr:`service_class`, which tests may replace.

        :returns: The service.
        """
        return self.service_class()


class LLMHostView(LLMHostViewBase):
    """
    The view of one LLMHost, which reads it, or destroys and deletes it.

    LLMHosts are created and updated with manifests, so it has no ``POST`` or ``PUT``.
    """

    serializer_class = LLMHostSerializer

    def get(self, request: Request, *args, **kwargs):
        """
        Return an LLMHost that the user may read.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The url's ``hashed_id`` or ``llmhost_id``.
        :returns: The LLMHost, as a :class:`~smarter.apps.backoffice.llmhost.contract.models.LLMHostApiLLMHost`.
        :raises Http404: If there is no such LLMHost that the user may read.
        """
        llmhost = self.get_llmhost(request, **kwargs)
        return Response(LLMHostApiLLMHost.from_model(llmhost, request.user).model_dump(mode="json"))

    def delete(self, request: Request, *args, **kwargs):
        """
        Queue the deletion of an LLMHost that the user owns: its Kubernetes resources, then the LLMHost.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The url's ``hashed_id`` or ``llmhost_id``.
        :returns: A 202. The infrastructure worker deletes it (``delete_llmhost``). It is a 400 or a 503 if the service
            refuses.
        :raises Http404: If there is no such LLMHost that the user owns.
        """
        llmhost = self.get_llmhost(request, owner=True, **kwargs)
        user_profile = llmhost.user_profile
        try:
            queue_delete(llmhost, service=self.get_service())
        except LLMHostServiceError as e:
            return service_error(e)
        invalidate_all_cached_llmhosts_for_user_profile(user_profile)
        return Response(status=HTTPStatus.ACCEPTED)


class LLMHostStatusView(LLMHostViewBase):
    """Check an LLMHost's status, now."""

    def get(self, request: Request, *args, **kwargs):
        """
        Observe an LLMHost that the user may read, in the cluster, now.

        The observation is saved only when the user owns the LLMHost.

        :param request: The request.
        :returns: The LLMHost's status.
        """
        llmhost = self.get_llmhost(request, **kwargs)
        is_owner = llmhost.user_profile.user == request.user
        observation = self.get_service().observe(llmhost, persist=is_owner)
        return host_status(llmhost, observation)


class LLMHostLogsView(LLMHostViewBase):
    """The recent logs of an LLMHost that the user owns."""

    def get(self, request: Request, *args, **kwargs):
        """
        Return the inference server's last ``?tail=`` log lines, 200 by default.

        :param request: The request.
        :returns: The logs, or 400 if ``tail`` is not an integer.
        """
        llmhost = self.get_llmhost(request, owner=True, **kwargs)
        try:
            tail = int(request.query_params.get("tail", 200))
        except ValueError:
            return error("tail must be an integer.")
        try:
            logs = self.get_service().logs(llmhost, tail=tail)
        except LLMHostServiceError as e:
            return service_error(e)
        return Response(LLMHostApiLogs(llmhost=llmhost.name, logs=logs).model_dump(mode="json"))


class LLMHostPlanView(LLMHostViewBase):
    """The Kubernetes resources that deploy would apply, with secrets redacted."""

    def get(self, request: Request, *args, **kwargs):
        """
        Return the Kubernetes resources that deploying an LLMHost that the user owns would apply.

        :param request: The request.
        :returns: The resources, with secrets redacted.
        """
        llmhost = self.get_llmhost(request, owner=True, **kwargs)
        try:
            resources = self.get_service().plan(llmhost)
        except LLMHostServiceError as e:
            return service_error(e)
        return Response(LLMHostApiPlan(llmhost=llmhost.name, resources=resources).model_dump(mode="json"))


class LLMHostDeployView(LLMHostViewBase):
    """Launch an LLMHost that the user owns."""

    def post(self, request: Request, *args, **kwargs):
        """
        Check that an LLMHost that the user owns can be launched, queue its launch, and invalidate the cache.

        The infrastructure worker applies its Kubernetes resources (``launch_llmhost``).

        :param request: The request.
        :returns: 202 with the LLMHost's status, and the message
            :attr:`~smarter.apps.backoffice.llmhost.enum.SAMLLMHostQueuedMessage.LAUNCH`
        """
        llmhost = self.get_llmhost(request, owner=True, **kwargs)
        try:
            observation = queue_launch(llmhost, service=self.get_service())
        except LLMHostServiceError as e:
            return service_error(e)
        invalidate_all_cached_llmhosts_for_user_profile(llmhost.user_profile)
        return host_status(llmhost, observation, HTTPStatus.ACCEPTED)


class LLMHostUndeployView(LLMHostViewBase):
    """Destroy the Kubernetes resources of an LLMHost that the user owns.

    ``?purge=true`` also deletes its model volume.
    """

    def post(self, request: Request, *args, **kwargs):
        """
        Queue the destruction of the Kubernetes resources of an LLMHost that the user owns.

        The infrastructure worker destroys them (``destroy_llmhost``).

        :param request: The request. ``?purge=true`` also deletes the model volume.
        :returns: 202 with the LLMHost's status, and the message
            :attr:`~smarter.apps.backoffice.llmhost.enum.SAMLLMHostQueuedMessage.UNDEPLOY`
        """
        llmhost = self.get_llmhost(request, owner=True, **kwargs)
        purge = str(request.query_params.get("purge", "false")).lower() == "true"
        try:
            queue_destroy(llmhost, purge=purge, service=self.get_service())
        except LLMHostServiceError as e:
            return service_error(e)
        invalidate_all_cached_llmhosts_for_user_profile(llmhost.user_profile)
        response = LLMHostApiUndeployed(
            llmhost=llmhost.name, status=llmhost.status, message=llmhost.status_message  # type: ignore[arg-type]
        )
        return Response(response.model_dump(mode="json"), status=HTTPStatus.ACCEPTED)


class LLMHostReportView(SmarterAuthenticatedAPIView):
    """A summary of the LLMHosts that the user owns: status, GPUs and cost."""

    def get(self, request: Request, *args, **kwargs):
        """
        Return a summary of the LLMHosts that the user owns.

        :param request: The request.
        :returns: The report.
        """
        llmhosts = LLMHost.objects.with_ownership_permission_for(user=request.user)  # type: ignore[attr-defined]
        llmhosts = llmhosts.select_related("user_profile__user").order_by("name")
        report = LLMHostService().report(llmhosts)
        return Response(report)


class LLMHostDiscoverView(SmarterAuthenticatedAPIView):
    """
    Search a model catalog for models to host.

    The query string is ``q``, the text to search for, ``task`` (``text-generation`` or ``embedding``), ``catalog``
    (``huggingface``, the default, or ``builtin``) and ``limit``.
    """

    def get(self, request: Request, *args, **kwargs):
        """
        Search a model catalog.

        Calls the catalog, e.g. the Hugging Face Hub.

        :param request: The request.
        :returns: The matching models, at most :data:`MAX_DISCOVERY_RESULTS`, or 400 if ``limit``
            is not an integer, or 503 if the catalog is unavailable.
        """
        params = request.query_params
        try:
            requested_limit = int(params.get("limit", 20))
        except ValueError:
            return error("limit must be an integer.")
        limit = min(requested_limit, MAX_DISCOVERY_RESULTS)
        limit = max(1, limit)
        try:
            models = LLMHostService().search_models(
                query=params.get("q"),
                task=params.get("task"),
                catalog=params.get("catalog", "huggingface"),
                limit=limit,
            )
        except LLMHostServiceError as e:
            return service_error(e)
        catalog_models = [LLMHostApiCatalogModel.from_model_info(model) for model in models]
        response = LLMHostApiDiscovery(models=catalog_models)
        return Response(response.model_dump(mode="json"))


class LLMHostDiscoverManifestView(SmarterAuthenticatedAPIView):
    """Draft a manifest: ``?repository=`` (required), ``?catalog=``, ``?engine=``, ``?name=``, ``?tokenSecret=``."""

    def get(self, request: Request, *args, **kwargs):
        """
        Draft an LLMHost manifest for a model in a catalog.

        :param request: The request.
        :returns: The manifest, or 400 if ``repository`` is missing, or 503 if the catalog is
            unavailable.
        """
        params = request.query_params
        repository = params.get("repository")
        if not repository:
            return error("repository is required.")
        try:
            manifest = LLMHostService().draft_manifest(
                repository,
                catalog=params.get("catalog", "huggingface"),
                engine=params.get("engine"),
                name=params.get("name"),
                token_secret=params.get("tokenSecret"),
            )
        except LLMHostServiceError as e:
            return service_error(e)
        return Response(LLMHostApiDraftManifest(manifest=manifest).model_dump(mode="json"))


class LLMHostListView(ContractListMixin, SmarterAuthenticatedListAPIView):
    """
    The list of the LLMHosts that the user may read, by name.

    They are all in one response, without pages.
    """

    serializer_class = LLMHostSerializer
    contract_model = LLMHostApiLLMHost

    def item(self, row):
        """
        Return an LLMHost as an item of the response.

        :param row: The LLMHost.
        :returns: Its JSON, whose ``canDelete`` says whether the requesting user may delete it.
        """
        return LLMHostApiLLMHost.from_model(row, self.request.user).model_dump(mode="json")

    def get_queryset(self, *args, **kwargs) -> QuerySet[LLMHost]:
        """
        Return the LLMHosts that the user may read, by name.

        :param args: Unused.
        :param kwargs: Unused.
        :returns: The LLMHosts.
        """
        return LLMHost.objects.with_read_permission_for(user=self.request.user).order_by("name")  # type: ignore[attr-defined]
