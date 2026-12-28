# pylint: disable=W0718,W0613
"""
The views of the MCPClient REST api, ``/api/v1/mcpclients/``.

MCPClients are created and updated by applying manifests, with ``smarter apply``, so these views do not create or update
them. They list, read and delete MCPClients, and connect to their MCP servers:

- ``GET mcpclients/``: the MCPClients that the user may read.
- ``GET mcpclients/<hashed_id>/``: an MCPClient that the user may read.
- ``DELETE mcpclients/<hashed_id>/``: delete an MCPClient that the user owns.
- ``GET mcpclients/<hashed_id>/tools/``: the tools that the MCPClient offers the LLM, from its cached catalog.
  ``?refresh=true`` reconnects to the server first.
- ``POST mcpclients/<hashed_id>/refresh/``: reconnect to the MCP server, and return the MCPClient's status.
- ``POST mcpclients/<hashed_id>/tools/<tool_name>/``: call a tool, with the JSON request body as its arguments. Only the
  owner may call tools.
- ``GET mcpclients/<hashed_id>/pins/``: the MCPClient's pinned tool definitions, newest first. ``?state=pending`` lists
  those that await a decision. See :mod:`smarter.apps.backoffice.mcpclient.pins`.
- ``POST mcpclients/<hashed_id>/pins/<pin_id>/approve/`` and ``.../reject/``: decide whether the LLM may be offered a
  definition. Only the owner may decide, and each decision is journaled.

The responses are built from the models of :mod:`smarter.apps.backoffice.mcpclient.contract.models`, which the Smarter
api's OpenAPI document publishes. Errors are Django REST framework's ``{"detail": ...}``. A failed connection to the MCP
server adds the MCPClient's connection status beside it.
"""

from http import HTTPStatus
from typing import Optional

from django.db.models import QuerySet
from django.http import Http404
from rest_framework.request import Request
from rest_framework.response import Response

from smarter.apps.backoffice.mcpclient.caching import (
    get_cached_catalog,
    invalidate_all_cached_mcpclients_for_user_profile,
    invalidate_cached_catalog,
)
from smarter.apps.backoffice.mcpclient.connection import (
    MCPServerConnection,
    is_tool_allowed,
)
from smarter.apps.backoffice.mcpclient.contract.models import (
    MCPClientApiMCPClient,
    MCPClientApiPin,
    MCPClientApiPins,
    MCPClientApiStatus,
    MCPClientApiStatusError,
    MCPClientApiToolResult,
    MCPClientApiTools,
)
from smarter.apps.backoffice.mcpclient.exceptions import (
    SmarterMCPClientConfigurationError,
    SmarterMCPClientException,
    SmarterMCPClientPermissionError,
)
from smarter.apps.backoffice.mcpclient.execution import call_tool
from smarter.apps.backoffice.mcpclient.models import (
    MCPClient,
    MCPToolPin,
    MCPToolPinState,
)
from smarter.apps.backoffice.mcpclient.pins import decide
from smarter.apps.backoffice.mcpclient.serializers import MCPClientSerializer
from smarter.apps.backoffice.mcpclient.signals import mcpclient_called
from smarter.apps.backoffice.mcpserver.services import acting_user
from smarter.apps.core.account.api.token_authentication_helpers import (
    SmarterAuthenticatedAPIView,
    SmarterAuthenticatedListAPIView,
)
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.platform.api.contract import ContractListMixin
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.MCPCLIENT_LOGGING])


def status_error(mcpclient: MCPClient, e: SmarterMCPClientException) -> Response:
    """
    Return the response to a failed connection: the error, beside the MCPClient's connection status.

    :param mcpclient: The MCPClient.
    :param e: The error.
    :returns: The response, whose HTTP status is :func:`error_status`'s.
    """
    status = MCPClientApiStatus.from_model(mcpclient)
    error = MCPClientApiStatusError(**status.model_dump(), detail=e.message)
    return Response(error.model_dump(mode="json"), status=error_status(e))


def error_status(e: SmarterMCPClientException) -> int:
    """
    Return the HTTP status that reports an MCPClient error.

    :param e: The error.
    :returns: 403 if the manifest doesn't allow the tool or the resource, 400 if the MCPClient is misconfigured, or 502
        if the MCP server could not be reached or answered incorrectly.
    """
    if isinstance(e, SmarterMCPClientPermissionError):
        return HTTPStatus.FORBIDDEN
    if isinstance(e, SmarterMCPClientConfigurationError):
        return HTTPStatus.BAD_REQUEST
    return HTTPStatus.BAD_GATEWAY


class MCPClientViewBase(SmarterAuthenticatedAPIView):
    """
    Base class for views of one MCPClient, identified by ``hashed_id`` or ``mcpclient_id``.

    :meth:`get_mcpclient` returns the MCPClient only if the user may read it, or, with
    ``owner=True``, only if the user owns it. Otherwise it raises :class:`~django.http.Http404`,
    so that the MCPClients of other accounts are not disclosed.
    """

    def mcpclient_id(self, **kwargs) -> Optional[int]:
        """
        Return the id of the MCPClient that the url names.

        :param kwargs: The url's arguments: ``hashed_id``, which wins, or ``mcpclient_id``.
        :returns: The id, or None if the url has neither.
        """
        hashed_id = kwargs.get("hashed_id")
        if hashed_id:
            return MCPClient.id_from_hashed_id(hashed_id)
        return kwargs.get("mcpclient_id")

    def get_mcpclient(self, request: Request, owner: bool = False, **kwargs) -> MCPClient:
        """
        Return the MCPClient that the url names, and send the ``mcpclient_called`` signal.

        :param request: The request.
        :param owner: Whether the user must own the MCPClient, rather than only be able to read it.
        :param kwargs: The url's arguments.
        :returns: The MCPClient, with its credentials and owner.
        :raises Http404: If the MCPClient does not exist, or the user may not access it.
        """
        mcpclient_id = self.mcpclient_id(**kwargs)
        if not mcpclient_id:
            raise Http404("MCPClient not found")
        queryset = (
            MCPClient.objects.with_ownership_permission_for(user=request.user)  # type: ignore[attr-defined]
            if owner
            else MCPClient.objects.with_read_permission_for(user=request.user)  # type: ignore[attr-defined]
        )
        mcpclient = queryset.select_related("credentials", "user_profile").filter(pk=mcpclient_id).first()
        if mcpclient is None:
            raise Http404("MCPClient not found")
        mcpclient_called.send(sender=self.__class__, mcpclient=mcpclient, request=request, args=(), kwargs=kwargs)
        return mcpclient


class MCPClientView(MCPClientViewBase):
    """
    Return one MCPClient, or delete it.

    There is no ``PUT`` or ``PATCH``: an MCPClient is changed by applying its manifest.
    """

    serializer_class = MCPClientSerializer

    def get(self, request: Request, *args, **kwargs):
        """
        Return an MCPClient that the user may read.

        :param request: The request.
        :returns: The response, a :class:`~smarter.apps.backoffice.mcpclient.contract.models.MCPClientApiMCPClient`.
        :raises Http404: If the user may not read it.
        """
        mcpclient = self.get_mcpclient(request, **kwargs)
        return Response(MCPClientApiMCPClient.from_model(mcpclient, request.user).model_dump(mode="json"))

    def delete(self, request: Request, *args, **kwargs):
        """
        Delete an MCPClient that the user owns, and invalidate the owner's cached MCPClients.

        :param request: The request.
        :returns: An empty response, with HTTP status 204.
        :raises Http404: If the user does not own it.
        """
        mcpclient = self.get_mcpclient(request, owner=True, **kwargs)
        user_profile = mcpclient.user_profile
        mcpclient.delete()
        if user_profile:
            invalidate_all_cached_mcpclients_for_user_profile(user_profile)
        return Response(status=HTTPStatus.NO_CONTENT)


class MCPClientToolsView(MCPClientViewBase):
    """Return the tools that an MCPClient offers the LLM."""

    def get(self, request: Request, *args, **kwargs):
        """
        Return the tools of the MCPClient's catalog that ``allowed_tools`` allows.

        :param request: The request. With ``?refresh=true``, Smarter reconnects to the server first.
        :returns: The response, a :class:`~smarter.apps.backoffice.mcpclient.contract.models.MCPClientApiTools`, or
            :func:`status_error`'s.
        :raises Http404: If the user may not read the MCPClient.
        """
        mcpclient = self.get_mcpclient(request, **kwargs)
        refresh = str(request.query_params.get("refresh", "false")).lower() == "true"
        try:
            catalog = get_cached_catalog(mcpclient, refresh=refresh)
        except SmarterMCPClientException as e:
            return status_error(mcpclient, e)
        tools = [tool for tool in catalog.tools if is_tool_allowed(mcpclient, tool.name)]
        return Response(MCPClientApiTools.from_catalog(mcpclient, catalog, tools).model_dump(mode="json"))


class MCPClientRefreshView(MCPClientViewBase):
    """Reconnect to an MCPClient's MCP server."""

    def post(self, request: Request, *args, **kwargs):
        """
        Drop the cached catalog, reconnect to the MCP server, and return the MCPClient's status.

        :param request: The request.
        :returns: The response, a :class:`~smarter.apps.backoffice.mcpclient.contract.models.MCPClientApiStatus`, or
            :func:`status_error`'s.
        :raises Http404: If the user does not own the MCPClient.
        """
        mcpclient = self.get_mcpclient(request, owner=True, **kwargs)
        invalidate_cached_catalog(mcpclient)
        try:
            get_cached_catalog(mcpclient, refresh=True)
        except SmarterMCPClientException as e:
            return status_error(mcpclient, e)
        return Response(MCPClientApiStatus.from_model(mcpclient).model_dump(mode="json"))


class MCPClientToolCallView(MCPClientViewBase):
    """Call one of an MCPClient's tools, for its owner only."""

    def post(self, request: Request, *args, **kwargs):
        """
        Call the tool that the url names, with the JSON request body as its arguments.

        The platform's own staff-only MCPServer endpoint learns who is calling. See
        :func:`smarter.apps.backoffice.mcpserver.services.acting_user`.

        :param request: The request. A body that isn't a JSON object calls the tool without arguments.
        :returns: The response, a :class:`~smarter.apps.backoffice.mcpclient.contract.models.MCPClientApiToolResult`, or
            an error with :func:`error_status`'s HTTP status.
        :raises Http404: If the user does not own the MCPClient.
        """
        mcpclient = self.get_mcpclient(request, owner=True, **kwargs)
        tool_name = kwargs.get("tool_name", "")
        arguments = request.data if isinstance(request.data, dict) else {}
        try:
            # the staff-only endpoint of this platform's MCPServer learns who is calling: see
            # smarter.apps.backoffice.mcpserver.services.acting_user.
            with acting_user(request.user):
                connection = MCPServerConnection(mcpclient)
            # through the tool runner, like every connection to the server (ADR-038).
            result = call_tool(connection, tool_name, arguments)
        except SmarterMCPClientException as e:
            return Response({"detail": e.message}, status=error_status(e))
        return Response(MCPClientApiToolResult.from_result(mcpclient, tool_name, result).model_dump(mode="json"))


class MCPClientPinsView(MCPClientViewBase):
    """Return an MCPClient's pinned tool definitions."""

    def get(self, request: Request, *args, **kwargs):
        """
        Return the MCPClient's pins, newest first.

        :param request: The request. ``?state=`` returns only the pins in that state.
        :returns: The response, a :class:`~smarter.apps.backoffice.mcpclient.contract.models.MCPClientApiPins`, or an
            error with HTTP status 400 for an unknown state.
        :raises Http404: If the user may not read the MCPClient.
        """
        mcpclient = self.get_mcpclient(request, **kwargs)
        pins = MCPToolPin.objects.filter(mcpclient=mcpclient).select_related("decided_by", "mcpclient")
        state = request.query_params.get("state")
        if state:
            if state not in MCPToolPinState.values:
                return Response(
                    {"detail": f"state must be one of {MCPToolPinState.values}."}, status=HTTPStatus.BAD_REQUEST
                )
            pins = pins.filter(state=state)
        ordered = list(pins.order_by("-created_at", "-pk"))
        return Response(MCPClientApiPins.from_pins(mcpclient, ordered).model_dump(mode="json"))


DECISIONS = {
    "approve": (MCPToolPinState.APPROVED, SmarterJournalCliCommands.APPROVE),
    "reject": (MCPToolPinState.REJECTED, SmarterJournalCliCommands.REJECT),
}
"""Each decision's url slug, the state it gives a pin, and its journal command."""


class MCPClientPinDecisionView(MCPClientViewBase):
    """Approve or reject one of an MCPClient's pinned tool definitions, for its owner only."""

    def post(self, request: Request, *args, **kwargs):
        """
        Approve or reject the pin, as the url's ``decision`` says, and journal the decision.

        :param request: The request.
        :returns: The journaled response, with the pin as a
            :class:`~smarter.apps.backoffice.mcpclient.contract.models.MCPClientApiPin`.
        :raises Http404: If the user does not own the MCPClient, or the decision or the pin is unknown.
        """
        mcpclient = self.get_mcpclient(request, owner=True, **kwargs)
        decision = kwargs.get("decision", "")
        if decision not in DECISIONS:
            raise Http404("Unknown decision")
        state, command = DECISIONS[decision]
        pin_id = int(kwargs.get("pin_id", 0))
        pin = MCPToolPin.objects.filter(mcpclient=mcpclient, pk=pin_id).first()
        if pin is None:
            raise Http404("Pin not found")
        decide(pin, state, request.user)
        model = MCPClientApiPin.from_model(pin)
        label = pin.name or "the server's instructions"
        data = {
            "data": model.model_dump(mode="json"),
            "message": f"MCPClient {mcpclient.name}: {label} {command.past_tense()[command.value]}.",
        }
        return SmarterJournaledJsonResponse(
            request=request,
            data=data,
            thing=SmarterJournalThings(SmarterJournalThings.MCPCLIENT),
            command=command,
        )


class MCPClientListView(ContractListMixin, SmarterAuthenticatedListAPIView):
    """
    Return the MCPClients that the user may read, a page at a time.

    Each is a :class:`~smarter.apps.backoffice.mcpclient.contract.models.MCPClientApiMCPClient`.
    """

    serializer_class = MCPClientSerializer
    contract_model = MCPClientApiMCPClient

    def item(self, row):
        """
        Return one MCPClient of the response, whose ``canDelete`` is computed for the requesting user.

        :param row: The MCPClient.
        :returns: The JSON of its model.
        """
        return MCPClientApiMCPClient.from_model(row, self.request.user).model_dump(mode="json")

    def get_queryset(self, *args, **kwargs) -> QuerySet[MCPClient]:
        """
        Return the MCPClients that the requesting user may read, ordered by name.

        :returns: The queryset.
        """
        return MCPClient.objects.with_read_permission_for(user=self.request.user).order_by("name")  # type: ignore[attr-defined]
