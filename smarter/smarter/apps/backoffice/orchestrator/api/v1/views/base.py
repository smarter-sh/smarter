# pylint: disable=W0611
"""
The base view of an Orchestrator's own endpoint, ``/api/v1/orchestrators/<id>/orchestrator/``.

:class:`OrchestratorApiBaseViewSet` finds the Orchestrator that a request names, and checks that it is ready and within
its budgets. No subclass handles a request yet: a run is started at ``/runs/`` instead, by
:class:`~smarter.apps.backoffice.orchestrator.api.v1.views.views.OrchestrationRunsView`.
"""

from http import HTTPStatus
from typing import Optional

from django.http import HttpRequest, HttpResponseNotAllowed, JsonResponse
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt

from smarter.apps.backoffice.orchestrator.models import (
    Orchestrator,
)
from smarter.apps.backoffice.orchestrator.serializers import OrchestratorSerializer
from smarter.apps.backoffice.orchestrator.signals import orchestrator_called
from smarter.apps.core.account.models import User
from smarter.apps.core.account.models.budget import (
    SmarterBudgetExceededError,
    charge_authorization,
)
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.common.const import SmarterHttpMethods
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

base_logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ORCHESTRATOR])
"""The module's logger, which the ``ORCHESTRATOR`` waffle switch turns on."""

logger = base_logger


# pylint: disable=too-many-instance-attributes
@method_decorator(csrf_exempt, name="dispatch")
class OrchestratorApiBaseViewSet(SmarterAuthenticatedNeverCachedWebView):
    """
    Find the Orchestrator that a request names, and check that it may be used, before the request is handled.

    The view is an ordinary Django view, whose caller must be authenticated. It is exempt from CSRF protection, because
    api clients authenticate with a key rather than a session. The subclass sets the Orchestrator's id or name, and
    :meth:`dispatch` then answers:

    - ``404`` if the Orchestrator does not exist, or the user may not read it.
    - ``400`` if it is not ready.
    - ``402`` if a budget of the Orchestrator, the user or the account is used up.

    Otherwise it sends the ``orchestrator_called`` signal, and passes the request on. ``GET`` is refused with ``405``,
    and no other handler is implemented here.
    """

    _orchestrator_id: Optional[int] = None
    _orchestrator: Optional[Orchestrator] = None
    _name: Optional[str] = None

    http_method_names: list[str] = ["get", "post", "options"]

    @property
    def orchestrator_id(self):
        """
        Return the Orchestrator's primary key.

        :returns: The key of the Orchestrator that was found, or else the one that the url names, or None.
        """
        return self.orchestrator.id if self.orchestrator else self._orchestrator_id  # type: ignore

    @property
    def name(self):
        """
        Return the Orchestrator's name.

        :returns: The name that the url gave, or else that of the Orchestrator that was found, or None.
        """
        if self._name:
            return self._name
        if self.orchestrator:
            self._name = self.orchestrator.name
        return self._name

    @property
    def orchestrator(self):
        """
        Return the Orchestrator that the request names, which is read from the database once.

        It is found by its primary key, or else by its name in the user's account. Another user's private Orchestrator
        is not found.

        :returns: The Orchestrator, or None if there is none that the user may read.
        """
        if self._orchestrator is None:
            # resolve it lazily from the id or name that dispatch() received
            if self._orchestrator_id:
                orchestrators = Orchestrator.objects.filter(pk=self._orchestrator_id)
            elif self._name and self.account:
                orchestrators = Orchestrator.objects.filter(user_profile__account=self.account, name=self._name)
            else:
                return None
            if isinstance(self.user, User):
                # leave out other users' private Orchestrators.
                orchestrators = Orchestrator.restrict_readable(orchestrators, self.user)
            self._orchestrator = orchestrators.first()
        return self._orchestrator

    @property
    def formatted_class_name(self) -> str:
        """
        Return the view's name and id, formatted for the log.

        :returns: The name, e.g.
            ``smarter.apps.backoffice.orchestrator.api.v1.views.base.OrchestratorApiBaseViewSet[4381]``.
        """
        class_name = f"{__name__}.{OrchestratorApiBaseViewSet.__name__}[{id(self)}]"
        return self.formatted_text(class_name)

    def setup(self, request: HttpRequest, *args, **kwargs):
        """
        Log the request, at DEBUG, and set up the view.

        Django calls it before :meth:`dispatch`.

        :param request: The request.
        :param args: The url's positional arguments.
        :param kwargs: The url's keyword arguments.
        """
        logger.debug(
            "request: %s %s",
            request.method,
            request.path,
        )
        super().setup(request, *args, **kwargs)

    def dispatch(self, request: HttpRequest, *args, name: Optional[str] = None, **kwargs):
        """
        Find the Orchestrator, check that it may be used, and pass the request to its handler.

        Side effects: the request is charged against the budgets of the Orchestrator, the user profile and the account,
        and the ``orchestrator_called`` signal is sent.

        :param request: The request.
        :param args: The url's positional arguments.
        :param name: The Orchestrator's name, if the url has it.
        :param kwargs: The url's keyword arguments, of which ``orchestrator_id`` is the Orchestrator's primary key.
        :returns: The handler's response; ``404`` if there is no such Orchestrator; ``400`` if it is not ready; or
            ``402`` if a budget is used up.
        """
        self._orchestrator_id = kwargs.get("orchestrator_id")
        if self._orchestrator_id:
            kwargs.pop("orchestrator_id")
        else:
            self._name = self._name or name
        if not self.orchestrator:
            logger.warning(
                "found no Orchestrator with the name %s or the id %s that %s may read",
                self.name,
                self.orchestrator_id,
                self.user_profile,
            )
            return JsonResponse({}, status=HTTPStatus.NOT_FOUND.value)

        if not self.orchestrator.ready:
            data = {
                "data": {
                    "error": {
                        "message": "Could not initialize Orchestrator object.",
                        "account": self.account.account_number if self.account else None,
                        "orchestrator": OrchestratorSerializer(self.orchestrator).data if self.orchestrator else None,
                        "user": self.user.username if self.user else None,
                        "name": self.orchestrator.name,
                    },
                },
            }
            logger.debug("Orchestrator not ready")
            return JsonResponse(data=data, status=HTTPStatus.BAD_REQUEST.value)

        if self.orchestrator:
            try:
                charge_authorization(
                    [r.record_locator for r in (self.orchestrator, self.user_profile, self.account) if r is not None],  # type: ignore
                    self.__class__.__name__,
                )
            except SmarterBudgetExceededError as e:
                return JsonResponse(
                    data={"error": "budget_exceeded", "message": e.message}, status=HTTPStatus.PAYMENT_REQUIRED.value
                )
            orchestrator_called.send(
                sender=self.__class__,
                orchestrator=self.orchestrator,
                request=request,
                data=self.data,
                args=args,
                kwargs=kwargs,
            )

        return super().dispatch(request, *args, **kwargs)

    # pylint: disable=W0613
    def get(self, request, *args, name: Optional[str] = None, **kwargs):
        """
        Refuse a ``GET`` request.

        :param request: The request.
        :param args: The url's positional arguments, which are ignored.
        :param name: The Orchestrator's name, which is ignored.
        :param kwargs: The url's keyword arguments, which are ignored.
        :returns: ``405 Method Not Allowed``, whose ``Allow`` header names ``POST``.
        """

        return HttpResponseNotAllowed(permitted_methods=[SmarterHttpMethods.POST])
