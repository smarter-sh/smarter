# pylint: disable=W0718,W0613
"""
Guardrail api/v1/guardrails views.

Guardrails are created and updated by applying manifests, with ``smarter apply``, so these
views do not create or update them:

- ``GET guardrails/``: the Guardrails that the user may read, including the built-in ones.
- ``GET guardrails/<hashed_id>/``: a Guardrail that the user may read.
- ``DELETE guardrails/<hashed_id>/``: delete a Guardrail that the user owns.
- ``POST guardrails/<hashed_id>/evaluate/``: dry-run a Guardrail on a text, e.g. to test a new
  guardrail. The JSON body is ``{"text": "...", "stage": "input"}``, where ``stage`` is input, output, tool,
  definition (the text is then a tool's description) or arguments (the text is then a tool call's one argument).
  It records no events.
- ``GET guardrails/<hashed_id>/events/``: the latest events of a Guardrail that the user owns, on the LLMClients and
  Proxies that they manage. An event excerpts a prompt, so the owner of a Guardrail that other accounts use doesn't
  see theirs: see :func:`~smarter.apps.backoffice.guardrail.services.visibility.visible_events`.

The responses are built from the models of :mod:`smarter.apps.backoffice.guardrail.contract.models`, which the
Smarter api's OpenAPI document publishes. Errors are Django REST framework's ``{"detail": ...}``.

.. note::

    **Experimental.** The Guardrail was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.
"""

from http import HTTPStatus

from django.db.models import QuerySet
from django.http import Http404
from rest_framework.exceptions import ParseError
from rest_framework.request import Request
from rest_framework.response import Response

from smarter.apps.backoffice.guardrail.caching import (
    invalidate_all_cached_guardrails_for_user_profile,
)
from smarter.apps.backoffice.guardrail.contract.models import (
    GuardrailApiEvaluation,
    GuardrailApiEvent,
    GuardrailApiEvents,
    GuardrailApiFinding,
    GuardrailApiGuardrail,
)
from smarter.apps.backoffice.guardrail.models import Guardrail, GuardrailStage
from smarter.apps.backoffice.guardrail.serializers import GuardrailSerializer
from smarter.apps.backoffice.guardrail.services import GuardrailPipeline
from smarter.apps.backoffice.guardrail.services.visibility import visible_events
from smarter.apps.backoffice.guardrail.signals import guardrail_called
from smarter.apps.backoffice.mcpclient.connection import MCPToolInfo
from smarter.apps.backoffice.mcpclient.pins import tool_definition, tool_definition_json
from smarter.apps.core.account.api.token_authentication_helpers import (
    SmarterAuthenticatedAPIView,
    SmarterAuthenticatedListAPIView,
)
from smarter.apps.core.platform.api.contract import ContractListMixin
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.openai.messages import (
    content_text,
    reply,
    reply_texts,
    tool_message,
    user_message,
)

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.GUARDRAIL_LOGGING])

MAX_EVALUATE_LENGTH = 20000
"""The maximum length of the text of a dry run."""
MAX_EVENTS = 100
"""The maximum number of events returned."""


EVALUATED_STAGES = (
    GuardrailStage.INPUT,
    GuardrailStage.OUTPUT,
    GuardrailStage.TOOL,
    GuardrailStage.DEFINITION,
    GuardrailStage.ARGUMENTS,
)
"""The stages that a dry run screens a text as."""

EVALUATED_TOOL_NAME = "evaluated_tool"
"""The name of the tool whose description a dry run of the definition stage screens."""

EVALUATED_ARGUMENT_NAME = "text"
"""The name of the one argument that a dry run of the arguments stage screens."""


def evaluate(guardrail: Guardrail, text: str, stage: str) -> GuardrailApiEvaluation:
    """
    Dry-run a guardrail on a text, as the stage that it would be screened in.

    The text is the user's message (input), the LLM's reply (output), a tool's result (tool), the description of an MCP
    server's tool (definition), or the one argument of a tool call (arguments). No event is recorded.

    :param guardrail: The guardrail, which must run on ``stage``.
    :param text: The text.
    :param stage: One of :data:`EVALUATED_STAGES`.
    :returns: Whether it triggered, the disposition, the text after its action, and its findings.
    """
    pipeline = GuardrailPipeline([guardrail], record_events=False)
    if stage == GuardrailStage.INPUT:
        result = pipeline.run_pre([user_message(text)])
        screened_message = result.messages()[0]
        output = content_text(screened_message.get(OpenAIMessageKeys.MESSAGE_CONTENT_KEY))
    elif stage == GuardrailStage.TOOL:
        result = pipeline.run_tool(tool_message(text))
        screened_tool_message = result.tool_message()
        output = content_text(screened_tool_message[OpenAIMessageKeys.MESSAGE_CONTENT_KEY])
    elif stage == GuardrailStage.DEFINITION:
        definition = tool_definition_json(tool_definition(MCPToolInfo(name=EVALUATED_TOOL_NAME, description=text)))
        result = pipeline.run_definition(definition)
        output = str(result.definition().get("description", ""))
    elif stage == GuardrailStage.ARGUMENTS:
        result = pipeline.run_arguments({EVALUATED_ARGUMENT_NAME: text})
        output = str(result.arguments().get(EVALUATED_ARGUMENT_NAME, ""))
    else:
        result = pipeline.run_post(reply([text]))
        screened_completion = result.completion()
        output = reply_texts(screened_completion)[0]
    outcome = result.outcomes[0] if result.outcomes else None
    return GuardrailApiEvaluation(
        guardrail=guardrail.name,
        stage=stage,  # type: ignore[arg-type]
        triggered=bool(result.triggered_findings),
        disposition=result.disposition,
        text=output,
        message=result.fallback_message,
        error=outcome.error if outcome else None,
        duration_ms=outcome.duration_ms if outcome else None,
        findings=[
            GuardrailApiFinding(confidence=finding.confidence, rationale=finding.rationale, matches=finding.matches)
            for finding in result.triggered_findings
        ],
    )


class GuardrailViewBase(SmarterAuthenticatedAPIView):
    """
    Base class for views of one Guardrail, identified by ``hashed_id`` or ``guardrail_id``.

    :meth:`get_guardrail` returns the Guardrail only if the user may read it, or, with
    ``owner=True``, only if the user owns it. Otherwise it raises :class:`~django.http.Http404`,
    so that the Guardrails of other accounts are not disclosed.
    """

    def get_guardrail(self, request: Request, owner: bool = False, **kwargs) -> Guardrail:
        """
        Return the Guardrail in the URL, if the user may read it, or own it.

        Sends the ``guardrail_called`` signal for the Guardrail it returns.

        :param request: The API request, whose user is checked.
        :param owner: True to require ownership permission, rather than read permission.
        :param kwargs: The URL kwargs, with either ``hashed_id`` or ``guardrail_id``.
        :returns: The Guardrail.
        :raises Http404: when the URL has no id, or the Guardrail does not exist or the user may
            not read (or own) it.
        """
        hashed_id = kwargs.get("hashed_id")
        guardrail_id = Guardrail.id_from_hashed_id(hashed_id) if hashed_id else kwargs.get("guardrail_id")
        if not guardrail_id:
            raise Http404("Guardrail not found")
        queryset = (
            Guardrail.objects.with_ownership_permission_for(user=request.user)  # type: ignore[attr-defined]
            if owner
            else Guardrail.objects.with_read_permission_for(user=request.user)  # type: ignore[attr-defined]
        )
        guardrail = queryset.select_related("user_profile__user").filter(pk=guardrail_id).first()
        if guardrail is None:
            raise Http404("Guardrail not found")
        guardrail_called.send(sender=self.__class__, guardrail=guardrail, request=request)
        return guardrail


class GuardrailView(GuardrailViewBase):
    """
    The view of one Guardrail, which reads it or deletes it.

    Guardrails are created and updated with manifests, so it has no ``POST`` or ``PUT``.
    """

    serializer_class = GuardrailSerializer

    def get(self, request: Request, *args, **kwargs):
        """
        Return a Guardrail that the user may read.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The url's ``hashed_id`` or ``guardrail_id``.
        :returns: The Guardrail, as a :class:`~smarter.apps.backoffice.guardrail.contract.models.GuardrailApiGuardrail`.
        :raises Http404: If there is no such Guardrail that the user may read.
        """
        guardrail = self.get_guardrail(request, **kwargs)
        return Response(GuardrailApiGuardrail.from_model(guardrail, request.user).model_dump(mode="json"))

    def delete(self, request: Request, *args, **kwargs):
        """
        Delete a Guardrail that the user owns.

        :param request: The request.
        :param args: Unused.
        :param kwargs: The url's ``hashed_id`` or ``guardrail_id``.
        :returns: A 204, without content.
        :raises Http404: If there is no such Guardrail that the user owns.
        """
        guardrail = self.get_guardrail(request, owner=True, **kwargs)
        user_profile = guardrail.user_profile
        guardrail.delete()
        if user_profile:
            invalidate_all_cached_guardrails_for_user_profile(user_profile)
        return Response(status=HTTPStatus.NO_CONTENT)


class GuardrailEvaluateView(GuardrailViewBase):
    """Dry-run a Guardrail on a text."""

    def post(self, request: Request, *args, **kwargs):
        """
        Dry-run the Guardrail on a text.

        :param request: The request, whose JSON body has the ``text``, and the ``stage`` to screen it as: ``input``, the
            default, ``output``, ``tool``, ``definition`` or ``arguments``.
        :param args: Unused.
        :param kwargs: The url's ``hashed_id`` or ``guardrail_id``.
        :returns: The result, as a :class:`~smarter.apps.backoffice.guardrail.contract.models.GuardrailApiEvaluation`.
        :raises ParseError: If the text is missing or too long, or the Guardrail doesn't run on the stage. It is a 400.
        :raises Http404: If there is no such Guardrail that the user may read.
        """
        guardrail = self.get_guardrail(request, **kwargs)
        data = request.data if isinstance(request.data, dict) else {}
        text = data.get("text")
        stage = str(data.get("stage") or GuardrailStage.INPUT)
        if not isinstance(text, str) or not text:
            raise ParseError("text is required.")
        if len(text) > MAX_EVALUATE_LENGTH:
            raise ParseError(f"text must be at most {MAX_EVALUATE_LENGTH} characters.")
        if stage not in EVALUATED_STAGES:
            raise ParseError("stage must be input, output, tool, definition or arguments.")
        if not guardrail.runs_on(stage):
            raise ParseError(f"Guardrail {guardrail.name} does not run on {stage}.")
        return Response(evaluate(guardrail, text, stage).model_dump(mode="json"))


class GuardrailEventsView(GuardrailViewBase):
    """The latest events of a Guardrail that the user owns, on the LLMClients and Proxies that they manage."""

    def get(self, request: Request, *args, **kwargs):
        """
        Return the latest events of the Guardrail, newest first, at most :data:`MAX_EVENTS`.

        :param request: The request. Its query string can filter the events, by ``reviewed`` (``true`` or ``false``) and
            by ``disposition``.
        :param args: Unused.
        :param kwargs: The url's ``hashed_id`` or ``guardrail_id``.
        :returns: The events, as a :class:`~smarter.apps.backoffice.guardrail.contract.models.GuardrailApiEvents`.
        :raises Http404: If there is no such Guardrail that the user owns.
        """
        guardrail = self.get_guardrail(request, owner=True, **kwargs)
        all_events = guardrail.events.select_related("llmclient", "proxy")  # type: ignore[attr-defined]
        events = visible_events(request.user, all_events)
        reviewed = request.query_params.get("reviewed")
        if reviewed in ("true", "false"):
            events = events.filter(reviewed=reviewed == "true")
        disposition = request.query_params.get("disposition")
        if disposition:
            events = events.filter(disposition=disposition)
        rows = events.order_by("-created_at")[:MAX_EVENTS]
        response = GuardrailApiEvents(
            guardrail=guardrail.name, events=[GuardrailApiEvent.from_model(row) for row in rows]
        )
        return Response(response.model_dump(mode="json"))


class GuardrailListView(ContractListMixin, SmarterAuthenticatedListAPIView):
    """
    The list of the Guardrails that the user may read, the built-in ones included.

    They are in the order in which guardrails run, by priority, and all in one response, without pages.
    """

    serializer_class = GuardrailSerializer
    contract_model = GuardrailApiGuardrail

    def item(self, row):
        """
        Return a Guardrail as an item of the response.

        :param row: The Guardrail.
        :returns: Its JSON, whose ``canDelete`` says whether the requesting user may delete it.
        """
        return GuardrailApiGuardrail.from_model(row, self.request.user).model_dump(mode="json")

    def get_queryset(self, *args, **kwargs) -> QuerySet[Guardrail]:
        """
        Return the Guardrails the user may read, ordered by priority, then name.

        :param args: Unused.
        :param kwargs: Unused.
        :returns: The Guardrails the requesting user has read permission for.
        """
        return Guardrail.objects.with_read_permission_for(user=self.request.user).order_by("priority", "name")  # type: ignore[attr-defined]
