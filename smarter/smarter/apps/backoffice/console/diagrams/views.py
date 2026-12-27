"""
The endpoints of the web console's diagrams of a resource, under ``/api/web/console/diagrams/<record_locator>/``.

- ``prompt-path/``: ``GET`` what happens to a prompt, and ``POST`` a text, to see what the guardrails do to it
  (:mod:`~smarter.apps.backoffice.console.diagrams.prompt_path`). Of an LLMClient or a Proxy.
- ``budgets/``: which budget stops a prompt first (:mod:`~smarter.apps.backoffice.console.diagrams.budget_checks`). Of
  an LLMClient or a Proxy. ``?payer=owner`` is of the prompts that an LLMClient's owner pays for.
- ``change-reach/``: what a change reaches (:mod:`~smarter.apps.backoffice.console.diagrams.change_reach`). Of any
  resource.

A resource that doesn't exist, that the user may not read, or that has no such diagram, is the same 404.

These endpoints are part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from http import HTTPStatus
from typing import Optional

from django.db import models
from django.http import HttpRequest, JsonResponse
from django.utils.translation import gettext as _
from pydantic import ValidationError

from smarter.apps.backoffice.console.resource_detail import readable_instance
from smarter.apps.backoffice.proxy.models import Proxy
from smarter.apps.core.account.models import (
    SmarterBudgetExceededError,
    UserProfile,
    get_resolved_user,
)
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib import logging

from .budget_checks import budget_checks
from .change_reach import change_reach
from .contract import (
    MAX_TRIED_TEXT,
    DiagramModel,
    TriedText,
)
from .prompt_path import (
    PromptTarget,
    prompt_path,
    try_text,
)

logger = logging.getSmarterLogger(__name__)


class DiagramView(SmarterAuthenticatedNeverCachedWebView):
    """
    The base class of the diagrams' views.

    It finds the resource that the url names by its record locator, and answers with a diagram, or with a 404 for a
    resource that doesn't exist or that the user may not read.
    """

    http_method_names = ["get"]

    @staticmethod
    def instance(request: HttpRequest, record_locator: str) -> Optional[models.Model]:
        """
        Return the resource of the url, if the user may read it.

        :param request: The request.
        :param record_locator: The resource's record locator.
        :returns: The resource, or None.
        """
        return readable_instance(request.user, record_locator)

    def target(self, request: HttpRequest, record_locator: str) -> Optional[PromptTarget]:
        """
        Return the LLMClient or Proxy of the url, if the user may read it.

        :param request: The request.
        :param record_locator: Its record locator.
        :returns: The LLMClient or Proxy, or None, also for another kind of resource.
        """
        instance = self.instance(request, record_locator)
        if isinstance(instance, (LLMClient, Proxy)):
            return instance
        return None

    @staticmethod
    def reader(request: HttpRequest) -> UserProfile:
        """
        Return the profile of the user, in the account that they chose in the web console.

        :param request: The request.
        :returns: The profile, which pays for their prompts in the workbench.
        """
        return UserProfile.get_cached_object(user=get_resolved_user(request.user))  # type: ignore[arg-type]

    @staticmethod
    def answer(diagram: Optional[DiagramModel]) -> JsonResponse:
        """
        Return a diagram, or a 404 if there is none.

        :param diagram: The diagram, or None.
        :returns: The response.
        """
        if diagram is None:
            return JsonResponse({"error": _("Not found.")}, status=HTTPStatus.NOT_FOUND)
        return JsonResponse(diagram.to_json())


class PromptPathView(DiagramView):
    """
    What happens to a prompt that is sent to an LLMClient, or through a Proxy.

    A ``GET`` returns the guardrails and the model that the prompt passes. A ``POST`` runs those guardrails on a text
    that the user tries.
    """

    http_method_names = ["get", "post"]

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the guardrails that a prompt and its reply pass, and the model between them.

        :param request: The request.
        :param kwargs: ``record_locator``, from the url.
        :returns: A :class:`~smarter.apps.backoffice.console.diagrams.contract.PromptPath`, or a 404.
        """
        target = self.target(request, kwargs["record_locator"])
        return self.answer(prompt_path(request, target) if target else None)

    def post(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Run the guardrails on a text.

        The model never sees it, nothing is recorded, and the text is never logged.

        :param request: The request, whose body is a
            :class:`~smarter.apps.backoffice.console.diagrams.contract.TriedText`.
        :param kwargs: ``record_locator``, from the url.
        :returns: A :class:`~smarter.apps.backoffice.console.diagrams.contract.TryResult`, or a 400 for a text that is
            empty or too long, a 402 if a budget forbids a guardrail's model calls, or a 404.
        """
        target = self.target(request, kwargs["record_locator"])
        if target is None:
            return self.answer(None)
        try:
            tried = TriedText.model_validate_json(request.body)
        except ValidationError:
            message = _("Enter a text of at most %(count)s characters.") % {"count": MAX_TRIED_TEXT}
            return JsonResponse({"error": message}, status=HTTPStatus.BAD_REQUEST)
        try:
            result = try_text(target, tried, self.reader(request))
        except SmarterBudgetExceededError as e:
            return JsonResponse({"error": e.message}, status=HTTPStatus.PAYMENT_REQUIRED)
        logger.debug("tried a text on the guardrails of %s", target.record_locator)
        return self.answer(result)


class BudgetChecksView(DiagramView):
    """The budgets that a prompt must respect, and which stops it first."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the budgets.

        :param request: The request. ``payer`` is ``owner`` for the prompts that an LLMClient's owner pays for.
        :param kwargs: ``record_locator``, from the url.
        :returns: A :class:`~smarter.apps.backoffice.console.diagrams.contract.BudgetChecks`, or a 404.
        """
        target = self.target(request, kwargs["record_locator"])
        if target is None:
            return self.answer(None)
        payer = "owner" if request.GET.get("payer") == "owner" else "you"
        return self.answer(budget_checks(request, target, self.reader(request), payer))  # type: ignore[arg-type]


class ChangeReachView(DiagramView):
    """What a change to a resource reaches."""

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return everything that uses the resource, directly or not.

        :param request: The request.
        :param kwargs: ``record_locator``, from the url.
        :returns: A :class:`~smarter.apps.backoffice.console.diagrams.contract.ChangeReach`, or a 404.
        """
        instance = self.instance(request, kwargs["record_locator"])
        return self.answer(change_reach(request, instance) if instance else None)


__all__ = ["BudgetChecksView", "ChangeReachView", "DiagramView", "PromptPathView"]
